#!/usr/bin/env python3
"""qargi __guard: a PreToolUse hook for the local members' Bash, Monitor, Edit, Write, NotebookEdit, Read, Grep and Glob tools and their MCP tools. Reads the hook's
JSON on stdin and refuses (exit 2, reason on stderr) what would publish, reach out or change a skill, and a call of an MCP tool that the tool packs of the
member's role do not allow (MCP TOOLS, before the decisions, says which). A barrier, not
proof: a second barrier beside the git wrapper (which has no credentials) and `qargi local verify`; an agent that goes
out of its way can still get around it, which is why verify exists.

Two layers. The hook protocol (HOOK PROTOCOL below) is data: where in the hook's JSON the tool, the command, the paths and the working
directory are, which tool names are a shell, a write or a read, and how a refusal is given back (exit status and stream, or JSON on
standard output). It turns the hook's input into a neutral Call(kind, name, command, path, cwd) and a refusal into the hook's answer.
The decisions (judge and everything it calls) see only the Call. The shipped default hook is used
when the hook command names no provider; `--provider NAME` reads it from the barrier.hook of that provider's local definition instead
(the shipped ones and the library's), and a provider whose definition has no usable hook data refuses every call, in the plain way (exit 2,
reason on stderr), since it has no other. A refusal, a failure and an unknown class are given back in the provider's way.

Publishing: git push, send-pack, http-push, send-email and imap-send (they mail or upload what they are given), cvsexportcommit, daemon and instaweb, `p4 submit` and svn dcommit (only the subcommand, the first word after git's global options, counts: `git commit -m push` is no
push), the programs git-push, git-send-pack, git-http-push, git-receive-pack, git-send-email and git-imap-send, gh, ssh, scp, sftp, an rsync operand of the form host:path or rsync://, and
changing a remote. Git is also refused every way to run another command under a name the guard does not know: `-c` and `--config-env` with a key that defines an alias,
runs a program or reads another configuration file or tree (GIT_RUNS_CODE: alias.*, core.pager|editor|fsmonitor|hooksPath|sshCommand|askPass|gitProxy|worktree, include.path, includeIf.*.path,
diff.external, credential.*, filter.*, gpg.*, url.*.insteadOf, remote.*.url|uploadpack ...), and `git config` that writes such a key for later (set, --add, --replace-all or
KEY VALUE, in any scope or --file, after -C, the key read in any case), or that can write any key (--edit, a section renamed), or whose key a variable or xargs brings
(config_refusal); `--exec-path=DIR`, and the variables GIT_CONFIG_*, GIT_EXEC_PATH, GIT_SSH* in front of it. A git subcommand, or a qargi area or a verb of a gated area, that a variable or a substitution builds is refused.
Git through xargs (git_xargs_refusal) is refused with no subcommand written out (`echo push | xargs git`), or with a replacement string (-I, -J, -i, --replace;
one the guard cannot read, xargs_replace_of, too) that may stand in the subcommand or in git's options before it (`xargs -I@ git @`, `xargs -I@ git -c @ log`):
the subcommand comes from the input and could be push. In the same way `git remote` with no verb written out, and `git svn` and `git p4` with no verb or a
replacement in their words (the input could be add, dcommit or submit); `xargs git add` and `xargs -I{} git log -- {}` stay allowed.

Review is read-only as a rule. A member whose definition passes `--class read-only` (the hook command in its frontmatter; the
member's file sits in the runtime's agents directory in the checkout, which the guard protects outside a run's clone: qargi
writes nothing to the runtime's agents directory in the home) is held to it on every task. A member that serves several abilities passes no class
and falls back on `qargi local prepare`, which writes the task's ability to RUN/ability; the guard refuses any write to
that file and to the rest of the run's record (RUN_CONTROL), so a member cannot change the ability it is judged by. When the class says read-only, or
the nearest run directory above the call's cwd or file path says review, the guard also refuses an edit outside OUT (RUN/out: the report
and the manifest) and TMP (the temporary directory the lead's registry names for the run, and RUN/tmp), and a Bash command that writes anywhere else: a
redirection, a command that creates, changes or removes files, or a git command that changes the work tree or the history (bisect, symbolic-ref with a value,
reflog expire and delete, hash-object -w, unpack-objects and git lfs included).

Skills: only a person, through qargi's own skills, changes a skill, so the guard refuses a member
  - the lead's runs and agents: qargi local run|prepare|verify|close|reassign|clean (`local clean --discard` removes another run with no token), agent remove, project new and remove,
    review apply|done|save|widen (also through lib/review.sh, and a review verb in a variable), team run and task;
  - the verbs that change one: qargi skill|tool new|import|seal|remove|unlink|link|enable|disable|update|set-origin (update with --set-origin too), qargi skill accept|unaccept
    (they record which skills the owner accepts, in <packs>/accepted.json), qargi discover
    install, qargi packs apply|seed|link|unlink|member-skills|render|load (render writes a render directory, load the verified copies of the packs in
    the state; lib/packs.sh refuses both in a member run too), qargi project link|unlink (they link the project's skills, agents and memory into the
    checkout and the runtime's memory directory, which changes what a session loads) and qargi import (it restores the pack library; also through lib/transfer.py).
    Read-only verbs (list, show, check, effective, search, manifest, export) stay allowed. The verb is found after wrappers, inside `sh|bash -c STRING` and
    `eval STRING`, in the program a shell reads on its standard input (below), inside $(...) and backticks, and when the script is named directly or sourced (packs.sh, discover.py, and the scripts the shell
    verbs call: env_apply.py is env apply in any use (qargi env plan and apply run the project's dry-run and bootstrap commands: project code; env.py is env,
    found like linker.py, so env show stays open), jsonplan.py (the --json wrapper) is the verb it is given, packs_link.py is packs link|unlink and project_link.py is project link|unlink in any use, packs_audit.py store is skill accept|unaccept, marshal_handoff.py is marshal handoff,
    linker.py (the link engine) is packs link in any use, render.py (it can run the command a definition names) and install_record.py (the
    install engine install.sh runs: its uninstall and apply remove and relink what the install records list) are refused in any use;
    the last three have names a project may use for its own scripts, so only the files in the lib directory of the tool or of the installed
    copy count, found from the directory the command runs in; install.sh, the installer, is refused in any use (it writes and removes the
    links in the skills and agents directories and the install records, and the guard sees none of those writes in the command), and of it
    only the file at the top of the tool or of the installed copy counts, so an install.sh of a project or of the clone stays the member's.
    Known limit: the clone's own install.sh (and its lib/install_record.py) is the member's file, and in a clone of qargi it is a whole
    installer: run with the live HOME, `bash install.sh --user` moves every recorded runtime of the lead's install to the clone (a bare
    --user from another tool moves them all). The guard does not refuse it; the lead's verify of the patches is the backstop);
  - qargi project init (it stores a whole answers file, so it is a way to models.extensions, models.accept_no_barrier, models.accept_no_sandbox and models.reads_ack, which have gated verbs;
    found like the skill verbs), and qargi project set of any models answer, of release.*, of test_command, of gates, of env.*, of site.* (the commands, environment and site the lead later runs or builds), of packs.* (the opt-out of the render check), of git.* and review.* (the identity and the author rule qargi review apply gives the commits it applies, and the scrub command and trailer policy qargi review check runs), of ci.* and methodology_accepted (the CI jobs left out of the gate comparison, the deviations the lead accepts), of runs.* (the refs that verify and clean accept as a runtime's own), of lead, lead.push and every key below it, branches, branches.push_features and branches.push_develop (the push answers, what is pushed to origin without the owner being asked: a widening takes a plan token and the owner's words, and a member changes none; lead.model, lead.effort, lead.context_window and branches.delete_merged stay open) and of
    roles.<role>.tools, a whole role or roles (the tools env apply installs and local prepare checks out; the other answers stay open), and of profiles.<name>.runtime, a whole profile or profiles (the runtime a profile's members run on; the other answers of a profile stay open). A project verb the guard cannot read is
    refused: set with a path that is missing or built by xargs, a variable, a substitution, a brace or a glob; and any command with the word project,
    link, unlink, set, unset or init after it and a shell expansion or xargs in the segment (found again inside `sh -c` and `eval` strings with the quotes
    taken off, so a quote or a backslash inside the verb does not hide it). Whatever the verb would have said, it is not read. lib/gated_answers.py, the store behind
    provider enable|disable|accept (no environment variable or option opens project set to the two keys any more), is refused in any use;
  - setting QARGI_NESTED (it makes some verbs skip their plan-token check);
  - a write under a protected location: the pack library ($QARGI_CONF/packs, else $QARGI_HOME/config/packs, else
    ~/.qargi/config/packs), the credentials
    directory and the install records of the same configuration directories (install.json, the install.d directory of the manifests, the lock
    install.lock, and secret-scan, the directory of the allowlists of qargi secret-scan; not the rest of it: a member may run qargi verbs that
    change instances, agents or projects; the guard decides by the path a write construct names, never by the verb, and a
    read of a protected path stays allowed), the skills and agents directories the provider definitions name in their resources (user_dir, below
    the home: for Claude Code ~/.claude/skills and ~/.claude/agents; project_dir, found in any path outside the run's clone, a project's
    installed ones: .claude/skills and .claude/agents), ~/.claude/plugins, and the installed copy of the tool (the tool_root in install.json:
    the skills there are linked from ~/.claude/skills), and the render/ directory of the state (the renders a runtime loads
    its skills, tools and members from: what `packs apply --target RUNTIME` makes), its render-gate/ directory (the render gate's key, envelopes, intent
    journals and held receipts: Render gate state below), the providers/ directory of the state, its capabilities/, research/ and packs/
    directories (the lead's records of capability needs, research and the pack origins' last check; the library's transaction directory .txn and its lock .lock
    are in the pack library, protected with it), its backups/checkout/ directory (where an archive of a checkout's unmanaged files moves them, with its
    record), its plans/ directory (the record of each plan a verb printed a token for), the memory tiers (<root>/memory and
    ~/.qargi/memory), ~/.config/anthropic, the lead's own git configuration (~/.gitconfig, ~/.config/git, ~/.git: `git config --global|--system`, `--file` outside
    the clone and `git init` of the home directory included) and the lead's session files (lead_files: ~/.claude/settings.json, settings.local.json, CLAUDE.md,
    commands/, hooks/, ~/.claude.json, the shell startup files such as ~/.bashrc, ~/.ssh/config and authorized_keys), and the files the shell of the session's runtime
    reads before each command (shell_setup_roots: the directories resources.shell of a definition names below the runtime's own directory and below the one its
    variable moves it to, the files its variables name, and the file BASH_ENV names), for every member whatever its class. Inside the clone, found from the nearest `qargi local
    prepare` run directory, a project directory such as .claude/skills is the work product and stays writable; the path is resolved first, so a
    symbolic link in the clone that leads to a protected root is still denied. Edit, Write and
    NotebookEdit are decided by the resolved path (symbolic links followed). A Bash command is decided by a heuristic:
    a command that names a protected path as the destination of a write construct: a redirection (also `>file`
    without a space), tee, cp, mv, rm, ln, install, rsync, touch, mkdir, chmod, chown, truncate, shred, patch,
    `sed|perl -i`, `awk -i inplace`, ex, vi, vim, ed, rename, sqlite3, setfacl, mkfifo, `dd of=`, a git command that changes the tree or the repository (`--work-tree` and GIT_WORK_TREE
    name the place as -C does, `--git-dir` and GIT_DIR the repository of every git write, GIT_INDEX_FILE, GIT_OBJECT_DIRECTORY and GIT_COMMON_DIR the same when given in front of the command; `export|declare|typeset|readonly|local` of GIT_DIR, GIT_WORK_TREE and those three is refused, as the guard reads one command at a time; a top-level `--bare` the directory it is read in, for `git init` with no DIR, or whenever an option it does not know may have taken the DIR; the pathspecs of git rm, clean, checkout, restore and mv below the work tree, as a removal of what git matches with them, but for a dry run of git clean: git_pathspec_targets), find with -delete or -exec (rooted above a protected directory too when it removes), the command after find -exec|-execdir|-ok|-okdir
    and parallel (a command of its own), ln of a protected location or a directory above one (a glob source by each word it makes; link, cp with -l, -s,
    --link or --symbolic-link, and rsync --link-dest DIR the same), and any argument of
    tar, unzip, curl or wget. `~`, $HOME, $QARGI_CONF, ${NAME:-x} and ${NAME%/} (by the value of NAME when the environment has it, else a write through it is
    refused) and cd are followed (a brace word is judged as the words it stands for; $OUT is the run's out
    directory when nothing in the command could set it; a cd only as the next paragraph says). What an agent edits in its own clone, the
    repository's `skills/` directory included, and in its run directories stays allowed: protection is by the
    resolved path relative to the roots above, never by the word `skills`.
Provider: `qargi provider accept` (it records that the owner accepts a provider surface with no read-only barrier, which lets a
read-only role run there, and with --executable or --clear pins the program a runtime's members are started with) is refused to a member,
found like the skill verbs, and so is every other provider verb that changes the
definitions (new, import, seal, remove, rename, enable, disable, attest, and any verb added later: only the ones in
PROVIDER_READ, list, show, effective, require-barrier, skills-dirs, of, layout, require-skills, launch, addenda, notes, model, runtimes, reads-warning, reads-ack and reads-info, stay allowed;
check records what it verified and may run a pack's code, and adapter-run runs the adapter, so both are refused with their own reasons).
Medium: `qargi medium list|show|check|lint` only read (MEDIUM_READ) and stay allowed; any other medium verb, and one added later, is refused (it would change
a medium pack of the library, which is protected with the rest of it, or it is a judge's: judge prepares a run, judge-record writes the lead's judge log and
judged reads it, STATE/media, which is protected as the history is; a read of STATE/media/judge is refused too: Judge state below).
Artifact: `qargi artifact check` only reads a pointer (ARTIFACT_READ) and stays allowed (lib/artifact.py reads no store in a member's run, and only a pointer of the
run's own clone); import, show and list, and any verb added later, are refused: they write or read the lead's artifact store, STATE/artifacts, which is
protected from a member's writes and reads (Artifact store below).
Generator: `qargi generator list|show|lint` only read (GENERATOR_READ) and stay allowed; any other generator verb, and one added later, is refused (it would change
a generator pack of the library, which is protected with the rest of it, or it spends).
Render: every verb of `qargi render` is refused, and lib/render_verbs.py and lib/render_adapter.py by name: the render gate signs with the lead's gate key, writes
the lead's intent journal and held receipts (STATE/render-gate, sealed: Gated and GateKeyed below) and runs the broker command of the project's answers.
Gate: `qargi gate check` only reads a key of the record ledger (GATE_READ) and stays allowed; run, merge, gc-subjects, key and any verb added later are
refused, and lib/gate.py and lib/gate_merge.py by name when they are the tool's: run signs a record with the lead's gate key and appends it to the lead's
ledger, merge merges on a passing record, gc-subjects deletes the subject refs of the lead's repository and key reads the lead's key.
Release: `qargi release publish` (it creates the GitHub release of a tag), `qargi release sign` (it signs the release files with the
lead's key), `qargi release site` (it commits the built documentation site on the lead's site branch), `qargi release assets` (it runs the
project's release.assets_command, project code, in a worktree of the tag), `qargi release fix` (it makes a worktree on the release branch
and, with --push, pushes it) and `qargi release step` (it marks a project's after-release step done in the lead's record) are refused to a member, found like the skill verbs, also as a verb held in a variable and through
lib/release.sh and lib/release_sign.py; the other release verbs stay allowed (they need a plan token and approval of their own).
Owner's signing and grants: `qargi release sign-tag` (the owner signs the release tag with a key of the owner's own, on the owner's terminal) is refused like `release sign`; so are
their `--request` (the request for a signature made on the owner's signing machine) and `--signature FILE` (the owner's signature, taken in), since the verb is refused whatever its options are.
Every `qargi grant` verb but list and show (key init, draft, issue, sub, revoke, review, uses, export, import, and one added later) is refused, found like the skill verbs, also
through lib/grant.sh, lib/grant.py (only its verify reads), lib/grant_ledger.py and lib/grant_cond.py (any use) when they are the tool's, and as a verb a variable or a
substitution builds or xargs brings; `--grant` (with a value, or abbreviated down to --gr) uses a grant in place of the owner's words and is refused in any qargi verb. A
member holds no grant; the verbs refuse it too, and the device is the owner's authentication: the guard only keeps a mistake from reaching it (docs: owner keys and their limits).
The cloud lead's push grant: `qargi credential setup` (it stores the lead's write token and records the grant, lead.push.cloud), `qargi lead grant` (it creates or rotates
the grant, with the owner's words typed at the terminal) and `qargi lead revoke` (it takes the grant away) are refused, found like the skill verbs, also through lib/cred.sh
and lib/lead.sh, as a verb a variable builds (credential and lead are areas whose built verb is refused) and through xargs with no verb written out; the verbs refuse a
member's run themselves too. `qargi credential check` (it probes a token) and `qargi lead status` only read and stay allowed.
Changelog: `qargi changelog renumber` without --check (it rewrites the changelog of a work tree) is the lead's, found like the skill verbs, also through
lib/changelog.sh and lib/changelog_numbers.py and when a word is held in a variable; `renumber --check` only reads and stays allowed.
Capabilities, research and pack origins: `qargi capability need|interpret|decide|brief|close|supersede` (they record or decide a need in the lead's records, with an audit
line) are the lead's, found like the skill verbs, also through lib/capability.py, as a verb held in a variable (capability is an area whose built verb is refused)
and through xargs; `capability list|show` only read and stay allowed. Research is the lead's in every spelling: `qargi research`, `qargi discover research`,
lib/research.py and lib/research_fetch.py in any use. Any qargi verb given --online (also --online=VALUE, and abbreviated down to --o) reaches outside hosts and
is refused; of the open verbs that take it, `discover search|show` and `packs outdated` are refused too with a word the guard cannot read (a variable, a
substitution, a brace or a glob) or through xargs, which could bring it, and stay allowed without it. lib/packs_origin.py, lib/packs_txn.py and
lib/packs_run_draft.py (the acquisition, the library transaction and the draft import behind skill|tool import, update and seal), lib/checkout_exclude.py
(it writes the checkout's exclude file) and lib/packs_audit.py archive-plan|archive-apply (any verb starting with archive: they plan and move a checkout's
unmanaged files) are refused by name, whether the file is there yet or not; packs_audit.py inventory reads and stays allowed, and so do `qargi skill lint`
and `qargi tool lint`. `qargi packs check --archive-unmanaged` (the verb in front of packs_audit.py archive-plan|archive-apply; with a value, abbreviated down to --a,
or any --archive... word) is refused, and so is packs check with a word the guard cannot read or through xargs, which could bring it (a redirection and its
file are no words qargi receives, unless an operator in the segment is quoted or escaped: `packs outdated demo < --online` and `packs check demo --json < "$f"`
stay open, `packs outdated demo '<' --online` does not); packs check without it
(--json too) only reads and stays allowed. packs_audit.py through xargs is refused with no verb written out, or with a replacement string (-I, -i, --replace,
or an option cluster the guard cannot read; one with any character but the plain ones of XARGS_PLAIN cannot be read either) that may stand in the verb: the input could be store or archive-*; with the verb written out
(`xargs -n1 python3 lib/packs_audit.py inventory`) the input is only operands, and a verb that only reads stays allowed.
Marshal: the feature marshal (`qargi marshal`) is changed only by the lead. The guard refuses a member
  - the verbs that change it: qargi marshal claim|set|renew|release|take|takeover|finish|enable|disable, found like the skill verbs
    (after wrappers, in `sh -c`, `eval`, $(...), through a path to bin/qargi or marshal.sh). status and check stay allowed, and so
    does handoff, which only reads, unless it is given --write (that makes a file, as only the lead's session may) or an argument
    held in a variable (it could be --write); any other verb,
    none, or one held in a variable is refused (fail closed);
  - the feature verbs that write the marshal: qargi feature start|finish|verify (start and finish create and finish the lead's record
    and push it with the lead's credentials, verify keeps the lease renewed), found the same way. list, status, merge and sync stay
    allowed (merge and sync ask the marshal, and status, merge and sync renew the lease of a feature this identity leads); any other verb or one held in
    a variable is refused. The marshal tells a member run by the working directory (below a run directory) and by the variable QARGI_MEMBER_RUN
    that `qargi local run` puts in the member's environment (a member that changes directory still renews nothing); the guard refuses a command that sets or
    unsets that variable, as it does QARGI_LEAD. A member started some other way carries no variable and is told by its directory alone;
    `qargi feature park` (it resets the parking branch to develop in the main checkout) and `qargi branch prune` (it deletes merged branches
    and the worktrees qargi made, and with --remote branches on origin; also through lib/branch.sh, and a verb held in a variable) are the
    lead's too, and are refused with wording of their own; so are `qargi upstream status` (it fetches into the lead's repository, which changes
    the remote-tracking refs that `qargi local verify` compares against a run's snapshot) and `qargi upstream sync` (it fast-forwards the branch
    that carries the upstream line and journals the move, from a plan and a token), also through lib/upstream.sh and as a verb held in a
    variable; `qargi upstream review` only reads the last fetch and stays allowed, and so is `qargi ref` (record --rewrite moves an agent branch and journals it, note journals a branch the lead made; any verb, also through lib/ref.sh);
    `qargi backlog done` (it moves an item out of the backlog file into the dated archive beside it and rewrites the file, from a plan and a token; any verb but list, also through lib/backlog.sh,
    lib/backlog.py and a verb held in a variable) is the lead's too, and `qargi backlog list` only reads and stays allowed; qargi project set of backlog.file is refused with the answers the lead later runs;
    `qargi flow` (plan check reads a plan file and writes nothing, but the command is the lead's under the current policy, and a verb added to it gets no member permission;
    the pure reader, python3 lib/run_plan.py, stays open as lib/backlog_graph.py does);
    `qargi history` (it reads the history of the whole-suite runs and the review reports of the lead and writes nothing, but the command is the lead's under the current policy,
    as backlog graph is; also through lib/history.py and lib/history_write.py, which append to the history);
    `qargi feature review` and lib/signoff.py, which writes the mark of a sign-off;
    `qargi prefs` (the owner's lasting rules, for the lead's session and the owner's terminal; also through lib/prefs.py, which refuses a member's run itself);
    `qargi suite` (run takes the slot of the queue of the whole-suite runs and runs a command in it, status reads the queue, serve runs the suite for another host and signs
    the result with the lead's key; all are the lead's under the current policy, as backlog graph is; also through lib/suite.sh, lib/suite_queue.py, lib/suite_serve.sh and
    lib/suite_remote.py, the scripts behind them);
  - a write under the features/ directory of the state ($QARGI_STATE, else <root>/state, and ~/.qargi/state), where the
    marshal keeps one record per open feature (and, beside them, the `.observed-<project>.json` clock cache of the shared-refs
    backend): decided like the other protected roots, reading stays allowed;
  - a write under the marshal/ directory of the state, where `marshal enable` keeps the per-project `.enabled` switch of the
    shared-refs backend: found and decided like features/, reading stays allowed;
  - a write under the runs/ directory of the state, where `qargi local verify` saves a copy of each passed run (OUT, the snapshots, the
    record) that `qargi review apply --from-saved` applies: decided like features/, reading stays allowed;
  - a write under the scrub_ok/ directory of the state, where `qargi review check` records the series whose declared take-in scrub passed and
    `qargi review apply` skips the scrub for a series recorded there: found and decided like features/, reading stays allowed;
  - a write under the attempts/ directory of the state, where qargi keeps the lifecycle record of each run with the snapshots its refs are compared with, and under
    approved/, where `qargi project set` of runs.owned_refs keeps the copy that `qargi local clean` compares the stored answer with (also through
    lib/owned_approval.py): found and decided like scrub_ok/, reading stays allowed; so are the commands of lib/attempts.py that change a lifecycle record and
    a shell that sources the tool's lib/lib.sh, whose functions run them; the commands that only read stay allowed;
  - a write under the task-checks/, finish-intent/, apply/ and push-requests/ directories of the state, where the finishing verbs of features and releases keep the record a re-run
    completes from, `qargi review apply` that of its apply: found and decided like scrub_ok/, reading is allowed;
  - a write under the history/, suite-logs/, suite-queue/ and suite-remote/ directories of the state, where feature verify, release verify and review check keep the history of the whole-suite
    runs and the review reports and the logs of the runs that history cites, where the queue of the whole-suite runs keeps its lock, its holder and its waiters and
    `qargi suite quiet` the quiet start of the lead's host (quiet.json), and where `qargi suite serve` keeps the runs it makes for other hosts and their signed results:
    found and decided like scrub_ok/, reading stays allowed;
  - a write under the handoff/ and busy/ directories of the state, where `marshal handoff --write` records when the note was written and
    feature verify and release verify record the whole-suite run in progress: `qargi lead compact-check` reads them. Found and decided
    like features/, reading stays allowed. `qargi lead usage` and `compact-check` only read and stay allowed;
  - a write to the ref journal of the state ($QARGI_STATE/ref-journal.jsonl, its lock and any rotated or temporary file next to
    it, e.g. ref-journal.jsonl.lock, .1, .tmp): the lead's record of the branch moves its own verbs made, which `qargi local verify`
    accepts as lead-side changes; and the same for the registry of local runs ($QARGI_STATE/local-runs.jsonl and the files like it), which names the
    temporary directory `qargi local clean` removes for each run, the declaration of verify.environment the lead last accepted (verify-env.json, also through
    lib/suite_env.py approved set and forget) and the audit log (audit.log; a qargi verb open to a member still adds its line, as the guard reads commands). Decided like features/; reading stays allowed. The journal is trusted only as far as the state
    directory is: an executor running as the same OS user could still edit the file by code the guard cannot see (HMAC-signed
    records are a later feature);
  - the verbs of the signed records: qargi marshal key|signers|resign (the lead's signing key, the allowed signers, a record signed
    with the key), refused with their own reason; and a write to the allowed signers ($QARGI_STATE/marshal/<project>.signers), to the
    signers of the whole-suite runs on another host (<project>.suite-signers beside it), both under the marshal/ root above, or to the acceptance marks ($QARGI_STATE/features/.accepted-r2-<project>.json, under features/), which the
    refusal names;
  - setting or unsetting QARGI_LEAD (the lead identity) or QARGI_INSTANCE (the id of this qargi instance, which a record names beside the lead id):
    an assignment, export, declare, printf -v, read or mapfile, unset or env -u in a command.
Signing key: the one credential a member may not even read is the lead's signing key for the marshal records,
  credentials/marshal_* (the private key and its public half) in any of the configuration directories above, and the key of a grant, credentials/grantee_* (`qargi grant key init`
  makes it), in the same way (KEY_PREFIXES), and grants/keys of the state (a sealed directory, GrantKeyed); grants/ of the state is written by the lead alone. The guard refuses
  the Read and Grep tools on it, and a Bash segment with any word that names it: after ~ and variables, braces,
  globs and symbolic links are resolved, in a `<` redirection (also one before the program, `exec 3<key`, or with no program at all), an `--opt=path` and in the text of a `-c` program. A directory that holds the key
  is refused as a source to the recursive readers (cp, rsync, tar, zip, ln, mv), not as the place they write to (`cp src ~/`, `tar -C ~ -x`); grep, rg, ag, find
  with an action and Grep are refused on the credentials directory itself only (a search that starts above it, `grep -r TODO ~`, is no read of the key; one that
  names the key is). ls, stat and test only look at it and stay allowed; the other credentials stay readable. The subscript and the operator of a parameter expansion
  (${arr[@]}, ${PIPESTATUS[0]}, ${#a[@]}, ${!a[@]}, ${X:-...}) are no glob, so a loop over an array is no read of the key; a default word with a glob (${X:-*}), a name
  that starts with marshal_ and a recursive reader of a braced word still are refused. The elements of an array literal (`a=(DIR/*)`, `a+=(...)`, `declare -a a=(...)`,
  `a=([k]=DIR/*)`) are judged as the words of `for x in WORDS` are. The plain assignments of the line (`d=DIR`, also after export, declare, typeset, local and readonly, `d+=...`,
  `for d in WORDS`, and a value built from another variable) are read before a later word is judged: `$d` and `${d}` stand for each value the line gives d, in the words, in a
  cd and in a string handed to eval or a shell (assignments by `read`, `printf -v`, a substitution or an array are not followed). They are resolved once each, in the order
  of the line, so a long chain of them (`x2=$x1/b; x3=$x2/b; ...`) is judged in time in proportion to its length; a value built from other names longer than 16384 characters, or a
  word read through variables as more than 256 words, is refused as a brace expression of more than 256 words is; a name given more than 32 values (a loop over more words
  than that, the same name set many times) is unknown from then on, like a variable the guard cannot read, so a path through it before a name that starts with marshal_ is refused. A word that holds a variable, a backtick or
  $(..) substitution, or an extglob pattern after a path in a credentials directory (`DIR/${X:-ma}rshal_x`, `DIR/m$X`, `DIR/`cmd`x`, `DIR/@(m)x`, or `$X` after a cd into
  it) is refused whatever it stands for, because the name it builds could be the key; the path before it may hold a glob (`cred*/${X:-m}x`). An extglob pattern is read as
  the glob `*`. Its reason says the guard cannot tell what the word names (a literal name is the way out); the others say the command would read the key.
  A word whose last component starts with marshal_ (the key's name prefix) and whose earlier components hold a variable, a command substitution or a backtick that
  is left unresolved (`$X/marshal_x`, `$(cmd)/marshal_x`, `DIR/../$X/marshal_x`, `d=$(cmd); cat $d/marshal_x`, a variable the member's shell has and the hook's environment
  lacks, `$LIB/marshal_refs.py`) is refused with the same reason: the directory could be the credentials directory, so the way out is a literal path. A variable the line
  assigns in plain words is resolved first and the real path is judged (`d=src; cat $d/marshal_x` stays allowed); a name the line also gives a value the guard cannot read
  (`d=src; d=$(cmd)`) stays unresolved. A `)` or `}` with no `(` or `{` before it in the directory part counts, as the end of a substitution whose text has spaces
  (`$(echo DIR)/marshal_x` reaches the guard cut at the space).
  This is best-effort: the guard reads text and cannot resolve every shell construct. A directory the line only reaches through a name it cannot resolve and a name that
  does not start with marshal_ (`$X/m*`, `$X/*`, `cd $X; cat *`, a bare `$d` that stands for the credentials directory), a script written and run, or code that reads a
  file itself are not seen.
  pushd and popd are followed like cd (a directory stack), a text scan reads `dir//key` and `dir/./key` as `dir/key`, and ln, mv and cp -s|-l
  are refused on a credentials directory (or a directory above one) as the recursive readers are, since a link made in the same command
  is a name the guard cannot resolve yet.
Research quotes: a member is never handed research quote text, and lib/research.py keeps it in three directories of the state's research/: quotes/ (the
  files --quotes writes for the owner), reports/ (each report holds its bounded quotes, text and all) and cache/ (each cached page holds the quotes its parser
  kept). A read below any of them is refused as a read of the signing key is: the Read tool on a file there, the Grep tool on one of the directories, a file
  there or research/ above them, and a Bash segment with a word that names such a file after ~, variables, braces, globs and links are resolved (also in a `<`
  redirection and in the text of a -c program), a recursive reader (cp, rsync, tar, zip, ln, mv) named on one of the directories or a directory above one, a
  search (grep, rg, ag, find with an action, and the Grep tool) that starts at one of them, below one, at research/ or at any directory above one that is there
  (the state, the home directory: unlike a search above the key's directory, it walks into them), and a word with a variable or a substitution after one of
  them or research/. ls, stat and test of them, and cd into them, stay allowed, and so does research/fetch.log, which holds no quote. The guard holds a member
  only: the lead's own session is not guarded here. The limits of the key's reading hold here too.
Judge state: the lead's judge salt (STATE/media/judge/salt, mode 600), the pending files of the judges at work (STATE/media/judge/pending/) and the judge log beside
  them are what the key of a judge's brief is rebuilt from, so lib/medium_judge.py writes the key nowhere while a judge works. A read below media/judge is refused
  as a read below research/quotes is, with its own reason: the same words, links, variables, recursive readers and searches, among them a search that starts at
  media/judge, at media/ above it or at any directory above that (the state, the home directory). ls, stat and test of it, and cd into it, stay allowed. This holds
  a member on a runtime whose hook runs the guard. A hookless runtime relies on its sandbox, which may confine only writes
  (docs/skills-tools-and-memory/media.md).
Artifact store: the lead's artifact store (STATE/artifacts: the objects of a medium's binary items and the index of their imports) is written by qargi artifact
  import alone and read by the lead: a write into it is refused as a write into the history is, and a read below it is refused as a read below media/judge is,
  with its own reason (Stored), the same words, links, variables, recursive readers and searches, among them a search that starts at artifacts/ or at a directory
  above it while the store is there (the state, the home directory). Unlike research/ and media/, the directory above it is the state itself, so a word with a
  variable after the state (STATE/$X) is not refused for it. ls, stat and test of it, and cd into it, stay allowed. A member checks a pointer with qargi artifact
  check, which reads no store in a member's run; the lead runs the check against the store (docs/skills-tools-and-memory/artifacts.md).
Render gate state: the render gate (lib/render_gate.py) keeps its private key (STATE/render-gate/gate_ed25519), the envelopes, the intent journals and the
  held receipt chains (STATE/render-gate/envelopes) in a private directory of its own, render-gate/ of the state (not render/, which holds the renders a
  runtime loads), which a write is refused for as a write into the history is. A read of the key (or of the temporary file it is made through) or of anything
  else below render-gate/ is refused as a read below media/judge is, with its own reason (GateKeyed for the key, Gated for the rest): the same words, links,
  variables, recursive readers and searches, among them a search that starts at render-gate/ or at a directory above it while the gate's state is there (the
  state, the home directory). Unlike media/, the directory above it is the state itself, so a word with a variable after the state (STATE/$X) is not refused
  for it. The renders in render/ stay readable, and ls, stat and test of the gate's state, and cd into render-gate/ (not below it), stay allowed.
Owner key files: the owner's keys lie outside qargi's directories, so they are found by what names them (design section 4, reads of owner key stubs):
  the file release.sign.key of each project's answers names (a ~/ read in HOME and in the account's home), the directory of the first sitting
  (~/owner-keys, docs/flow/owner-keys-sitting.md) and, wherever it lies, a file named as that page names the handle files (qargi-owner-*, not its .pub; only
  a file that is there, so the name as text is no read). A read of one is refused as a read below media/judge is, with its own reason (OwnerKeyed): the same
  words, links, variables, globs, recursive readers and searches; a recursive reader or a search of a directory that holds a handle file by that name is
  refused too (one level: a handle file of another name deeper down is not seen). The key of `release sign-tag --key FILE` is recorded nowhere: a file of
  another name in another directory is not seen. A security key's handle file is of no use without the device; a software key is passphrase-encrypted.
Residual for marshal handoff: xargs in front of it is refused (its arguments come from standard input), but other ways to build a command line the
guard does not parse (a shell loop that reads a file, `parallel`, a script written earlier) are not seen; the redirect form `... < args` into a
loop is accepted as residual, and `qargi local verify` and the lead's review of the output are what catch a note written by a member.
Not covered: code that writes or reads a file itself (node -e and the other interpreters, a script written earlier and run, a program an interpreter
reads from its standard input; of perl -e, ruby -e, python -c, awk and sed programs only the literal calls program_strings reads) unless it
names the key by its full path, a glob that expands to a protected path (for a write), a write to a path that starts with a variable the guard cannot resolve (`echo x > $p/f`
with p unknown: only the names after it are judged, tail_meets), a read of a path built from a variable the guard cannot see
(a variable the line does not assign in plain words and the hook's environment lacks, or one set from a command substitution, d=$(...), when the name after it does not
start with marshal_ or the variable is the whole word; a name the line gives more than 32 values, a loop over more words than that, is unknown in the same way; a name produced by a command substitution, cat $(echo ...), or by an echo piped to xargs).
A name the line assigns in plain words is taken for those values only as far as the line's own text goes: read, printf -v, a nameref, declare -l, select and word splitting can change it, which is why a cd through it
leaves the directory unknown. A name read, mapfile, readarray, getopts, select, printf -v, a nameref (declare -n) or a for with no `in` sets on the line is unknown
on that line (set_unread), not the environment's: a write target or a cd through it is judged as one through a variable the guard cannot resolve. On a line
that sources a file (`.`, `source`) every name is unknown in the same way (Assigned.sourced). For the read of the signing key such a name stands for every
value the line gives it in plain words (Assigned.reads) and for a directory the guard cannot name; a string handed to a shell or to eval is read with the
names and the values of the line around it.
The guard is best-effort and cannot resolve every shell construct.
Reading a Bash command (passes(), segments()): a word quoted $'...' (ANSI-C) or $"..." is read as the plain string it stands for (ansi_c); then the plain, conservative split. The line is cut at every ; && || | & and newline whatever the quotes, a comment
or a heredoc body, so a refused verb is found wherever a command could start, and it is refused as text too: `git commit -m "Docs; qargi packs seed" && make` is
refused, and a member writes a message to a file with its file tool and commits with `git commit -F FILE`. The first narrowing (mask_data(), for the verbs that change
a skill or the marshal; push, gh and ssh are read in the whole text): when EVERY command of the line is echo, cat, tee, grep, egrep, fgrep or git commit|log|status|diff|show|add
(they print, write or search the text and run nothing from it; not printf, whose -v assigns a variable; head, tail, wc, true and false may stand in the line too, they only cut, count or answer),
the ; | & and newlines inside a quoted string are blanks and a heredoc body is cut out, so
`git commit -m "Docs; qargi packs seed"` and a message written with `cat > msg <<'E'` are data. A backslash is text inside a single-quoted string, and inside a double-quoted one when it
escapes nothing there (a grep pattern with an escaped bar); one that escapes a quote, a backslash, a $, a backtick or a newline, and one outside a quoted string, keeps the plain split.
A commit message held by a quoted heredoc inside a double-quoted string, `git commit -m "$(cat <<'EOF' ... EOF)"` (the delimiter quoted, so the body is literal, and nothing but the end of the
substitution after the delimiter line), is data when it is the whole word after the -m (or --message, or a cluster that ends in m, as -am) of a git commit, in a line of such commands only (held_messages).
Another program in the line (a shell, make, a script, a
function, an assignment, a keyword, a group), a comment, a substitution, $'..', ${..}, a quote or heredoc never closed, or a heredoc
delimiter that starts with # keeps the plain split; a file named in quotes (in a word with < or > or the word after one, or a file of tee) is never
blanked. A line that does hold another command still has the heredoc bodies cut out that a plain writer (echo, cat, tee, grep, git commit ...) receives and does
not pipe on, so a script written with `cat > run.sh <<'E'` and then made executable is not read as the commands its text mentions; that holds only while every
other command of the line looks at files, makes, moves or removes them (HARMLESS: chmod, mkdir, ls, mv ...), so a shell, make, source, a script, an alias or an export
keeps the plain split (the file could be run there). The lines of such a body that
start a lead-only verb (qargi or one of its scripts, also behind sudo, env, a shell, a keyword, a redirection or a continuation; the word project; QARGI_LEAD,
QARGI_INSTANCE, QARGI_NESTED, QARGI_MEMBER_RUN; marshal_; $'..') stay, and with an unquoted delimiter so do the lines the outer shell expands (a substitution, ${..}, a backslash); a body that a shell reads
(`bash <<E`) or a pipe carries on is read whole. As the plain split never sees such a name whole, a word that still holds a ; | & or newline after quote removal and resolves into a protected
location (or names the signing key) is refused as a path (separator_path_refusal). The second narrowing is for a lead verb alone (member-lead-verb): a line
refused for one is read once more as text (mask_text) when every command of it is echo, cat, tee, grep, egrep, fgrep, head, tail, wc, true, false, cd, pushd, popd or printf without -v
(never git, which writes the repository it finds and runs its hooks, nor an interpreter such as python: it can start a process or write a file from its text); its single-quoted strings (a backtick and $( in them too), its double-quoted strings and heredoc bodies
with no substitution in them are data. The line is allowed when that reading finds no lead verb and the first one finds no other refusal. A $( ), <( ), >( ) or backtick substitution, also
inside double quotes, is a command of its own (the line is cut at it, and the text inside it is cut again on its own, so `cat <<<"$(qargi upgrade) x"` is read);
a line continuation is read both ways; `>|` is a redirection and is not cut; the keywords and groupings that a command follows (if, then, do, !, {, (, case
patterns, function definitions) and redirections written before it are skipped; an unbalanced quote falls back on the words with the quotes taken off.
The line is also cut as the shell cuts it (shell_cut: only at a separator no quote, backslash, substitution or comment holds, a heredoc body left out, and the text of each
substitution read the same way), so every command is judged at least once with the words bash gives it: the plain cut splits a word at a quoted or escaped
separator, which hid the program behind it (`env 'X=a;b' git push`); a refusal in any reading stands. A command line handed to a shell is read with its quotes
dropped and, when it holds one, with them kept (as_programs). That cut does not model every construct of bash (shell_scan names the ones it does not read:
a line continuation (a backslash right before a newline) outside quotes, ${..} and arithmetic, wherever it stands, arithmetic with << or >>, a case, a coproc, a select or the function keyword in command position (after the start, a separator, a ( or any of if, then,
elif, else, while, until, do, !, {, time that itself stands in command position, or an assignment there; never as the argument of a plain command; [[ ]] is not read
specially, so a ( or | in it opens command position too and a pattern that holds a reserved word right after one is refused), a function definition (any empty `()`, also after an extended-glob character, that does not follow NAME= or NAME+= at the start of a word: `f()`,
`f ( )`, `f+()`, `a-b=()`; `x=()`, `a+=()` and `declare -a a=()` are arrays), a for loop without in (`for
NAME do`), a reserved word or time glued to ( or { (`then(`, `if(`, `time(`, `for((`), time with an option or -- in command position, any reserved word but ]]
(then, do, if, time, {, ...) right after a ), }, ]], )), fi, done or esac that closes a compound command, glued to it or with only blanks between, a ! glued to a grouping
(!( !{ ![), a comment inside a substitution, a quote or substitution left
open, a quote in ${..} under double quotes, an escaped < or > before | or &, a heredoc or here-string an interpreter, or a shell when it holds a quote or a substitution, reads as its program): a line that holds one, at its
top, in a substitution or in a command line it hands a shell (handed_unread), is refused when nothing else refuses it (UNREAD_MESSAGE). These refusals
are a best-effort second layer that fails closed on the constructs listed and claims nothing beyond them; the member sandbox, where the runtime has one, is
the boundary.
A string handed to a shell (sh -c STRING, eval STRING) is read again, with the segments that follow it, and so is every other command line a segment hands
a shell (handed_strings): split --filter, tar --to-command, -I, --use-compress-program and --checkpoint-action=exec= (and I and F of tar's old-style first
word, tar xIf PROG FILE), script, su, runuser and flock -c, nc -c|-e,
trap's command, make SHELL=, socat EXEC: and SYSTEM:, git rebase --exec, difftool --extcmd, filter-branch --*-filter, submodule foreach and bisect run, PAGER,
EDITOR, VISUAL, MANPAGER, LESSOPEN, LESSCLOSE, BROWSER (each :-separated command), GIT_PAGER, GIT_EDITOR, GIT_SSH_COMMAND and PROMPT_COMMAND assigned in front of a
program, alone or by export|declare|typeset|readonly|local (BASH_ENV and ENV as `. VALUE`: the file a shell sources), the value of an alias, less +!CMD and
+|MCMD, the words watch (without -x), parallel and sem join (parallel's with each combination of the values of its sources put in its replacement strings,
or after the words: parallel_readings; a source the line does not show, its input or a file, is read as the variable PARALLEL_INPUT, which the line
does not give, and more than MAX_PARALLEL combinations are refused), the -c string of a shell behind xargs -I with each line the line shows on its input
in place of the replacement string (xargs_replaced; more than MAX_XARGS lines are refused), and a program word with a
blank (sudo -s 'CMD'); such a string is read with the values the line gives its variables (split's FILE as the piece's name, PREFIX*), also by the
read-only class's checks (review_refusal, handed_texts), and one that a command substitution builds is refused, a
sh -c or eval one too. The program text an interpreter is given on its command line (perl -e and -E, ruby -e, python -c, an awk program and its
-e and --source texts, a sed script and its -e and --expression scripts) is read from the whole simple command, past the cuts (program_strings): each
command its calls run (system, exec, backticks, qx, %x, a pipe open, subprocess, os.system and the exec and spawn functions, awk's system(), | and
getline pipes, sed's e) is a handed string, and each file they write, remove, make, move, copy or link (open for writing, unlink, File.write,
FileUtils, shutil, os, pathlib, awk's print > FILE, sed's w) is judged as the shell line that does the same (`: >> PATH`, `rm -rf -- PATH`,
`mkdir -p -- PATH`, `mv|cp -r|ln|ln -s -- A B`: as_effect). Such a call whose command or path is no literal (a variable, an interpolated or joined
string), code built while the program runs (eval, exec, s///ee, send, getattr ...), sed's e of the pattern space and a program a command
substitution builds are refused; a program with none of those calls runs and writes nothing the guard reads. A terminal
multiplexer that runs or types a command (tmux but its listing subcommands, screen but -ls, dtach, abduco, byobu, zellij), a scheduler (at, batch, crontab
but -l) and an editor given commands on its command line (vim -c, --cmd, +CMD, -S, -s, -e; ex) are refused (session_refusal). So is the program a shell (sh, bash, dash, zsh, ksh; source
and . of /dev/stdin, /dev/fd/0, /proc/self/fd/0 or -) takes from its standard input (sh -s, sh - or no file, the words xargs brings, -I included) or from a file a
command of the same line writes, when the line shows it (program_fed): a here-string, an echo or printf piped in (through cat and tee; printf's format filled in,
escapes decoded) or written to that file; a heredoc body is read by the plain split already, and a redirection glued to the shell (bash<<<TEXT) is a word of its own.
A program the line does not show is refused, since the guard cannot read it: a pipe from cat FILE, curl or any other program, `bash < FILE`, a descriptor, a process
substitution, a here-string or an echo that a variable or a substitution builds, a file cp, a download or any other writer makes in the same line. The member writes
the script with its file tool and runs `bash FILE`. No other file is guessed to be run later.
Where the shell is: the line is cut more than once (the substitutions cut out, left whole, and each on its own), and every cut starts in the directory of
the call. A plain `cd DIR` at the top level (and pushd, popd, and a cd after an && whose chain is cds alone) changes the directory of what follows when DIR
is there; a cd to a word a variable (one the environment lacks, and any expansion with an operator such as ${X#foo}), a substitution or a glob builds, with a CDPATH, or `env -C DIR` (and `builtin cd`) leaves the directory unknown (UNKNOWN_DIR),
and a write to a path that is not absolute is refused there; any other cd (inside ( ), a substitution, if/for/while/case, braces, a function, after || or `cmd &&`, before a pipe or &, in quoted text, a
here-document or a comment, an option, two directories, a DIR that is not there yet) leaves the old directory among those the shell may be in, `cd -` is
any directory the line has been in, and each command is judged from each of them (walk(); more than MAX_DIRS at once is refused).
A NUL byte, a command over 262144 characters, checks that take over BUDGET seconds (read inside the loops over words, targets, braces and project words, not
once per segment), a brace word that stands for more than MAX_BRACE words (or MAX_BRACE_WORK in all) and a glob that needs more than GLOB_DIRS directories
looked into, GLOB_LINKS links followed or GLOB_ENTRIES directory entries read to be expanded (glob_walk) are refused, since a hook that times out does not block.
A glob pattern is matched in time linear in its length (glob_matcher, glob_translate: a [ that nothing closes is a plain [, a class is translated by the
guard itself, bash's [^...], [[:class:]], [[=c=]] and [[.c.]] read as bash reads them (bash_bracket, never narrower; [^a] never matches a, unless a text of the
call escapes or quotes what follows a [, `[\\^a]`, whose ^ and ! are then read as literals too: QUOTED_LEAD), and a pattern longer than any name matches none), and
the budget is read before each pattern is compiled.
Write targets (write_targets()): a redirection (> >> >| <> &> >&FILE, N-prefixed, stuck to its word or not, alone or in front of the program), tee, cp mv ln
install rsync ditto (every operand of mv: the sources are removed; -t DIR, also in a cluster: -rt DIR), the files a wrapper writes (strace, ltrace and time -o,
valgrind --log-file, xvfb-run -e and -f, fakeroot -s, flock's lock file) and script's typescript and logs, tar and unzip extraction (below -C / -d, else where the
shell is), curl and wget output, patch (where the shell is, or -d DIR), git apply --directory, clone, init and worktree add DIR, dd of=, sort -o|--output, uniq INPUT OUTPUT, split and csplit (their files, as the glob PREFIX*: the
prefix x or xx where the shell is when none is given, csplit -b FORMAT with each conversion a *; split, csplit, patch and unzip given only --help or
--version, patch -v and unzip -h write nothing: asks_only), sed|perl -i, git --output=FILE, format-patch -o, archive -o, bundle create, and the
git subcommands that change the tree or the repository. A target that is an existing regular file with more than one name (a hard link), or the file a cp
into a directory writes, or one a glob in the target matches, or one below the directory a recursive copy (cp -r|-R|-a, rsync -r|-a with --inplace or
--append) goes over that the source tree holds too (copied_over, at most HARDLINK_WALK entries read), is refused for a command that writes into it (hard_linked; not for one that only
removes or replaces the name: mv, rm, ln, sed -i, install, rsync without --inplace, cp --remove-destination ...; nor for a source of a copy): a write
through any name changes the file, and its other names could be anywhere. The file tools
(Write, Edit, NotebookEdit) refuse such a path too. A target the shell would expand and the guard cannot read (a glob or a variable, a command
substitution) is refused when it could name a record file of the run (`> abilit?`, `> $F`, `cp x $D/ability`) or, for a command that makes or replaces
its file, whenever a variable or a substitution builds the name; a target with a variable the guard cannot resolve (one the environment lacks, one the line
builds from a substitution, and any expansion with an operator, ${X%x}, ${X:-y}, ${X/a/b}, whatever the line or the environment gives X; a bare $X or ${X} the line
assigns is read as each value the line gives it) is judged by its literal head and everything below it
(unresolved_root: `rm -rf PROJ/DIR/$X` takes PROJ/DIR, and the skills directory in it, when X is empty), and with no head by the directory the shell is in, when
the guard knows it, and by the names after it; since the value may hold `..`, the directory it starts in and each one above it, up to the one that
holds the home directory, refuse it too when a project's skills or agents directory is right in one or a protected root lies below one (climb_reach); a glob that can name a protected location is refused for a write, and an extglob pattern in the
target (@(..), *(..), +(..), ?(..), !(..)) is read as * too (extglob_readings), since bash with extglob on matches a name that starts with a dot with it. A directory that only lies above a protected location or the run
(/tmp, $HOME) is refused as an mv destination, or as the directory cp, install, rsync or ditto copies into, only when something moved or copied into it (each entry of
the content a copy merges: SRC/., rsync SRC/, -T) is, holds or has the name of the place (fits_beside, copy_places), and always with mv -T and rsync --delete. A command that takes a
directory away whole (rm, rmdir, mv, rename, find -delete, a git pathspec) takes every project's skills or agents directory below it too (holds_resource, at most HOLD_DIRS
directories looked into in one call; more is refused, and so is a directory below it that cannot be read). Under the read-only class the
variables a read-only tool takes its programs and options from (PATH, GIT_*, PAGER, BASH_ENV, RIPGREP_CONFIG_PATH, LD_* ...) may not be assigned (the member runs with the ones it was given); TMPDIR is never assigned: command dispatch sets it to the run's TMP (local_run.child_env), while an in-session member has the TMPDIR it inherited, which it checks before a test that writes. A write to
a git configuration or hook file (GIT_PLACE: ~/.gitconfig, ~/.config/git, .git/config, .git/hooks, .git/modules, .git/worktrees, config.worktree, info/attributes) in a
command that also runs git is refused for every member.
The run: a directory is a run when it holds ability and refs.before, or the clone and out directories beside any file of the record (RUN_CONTROL), and it is not
below the clone directory of another (a repository may hold a docs/tmpdir). RUN_CONTROL files, and the names the lead stages one under in the run directory before
renaming it over the file (RECORD_STAGING: .NAME.pub.*, NAME.tmp.*), are not written, moved, removed, copied or linked, nothing is
the run directory itself is no destination (a copy over it, an extraction, a link; run_dir_refusal), and the run directory is not removed or moved; under
`--class read-only` the run is not asked whether the member is read-only: a run that cannot be found refuses every write (NO_RUN), but a path in the TMP the lead's registry names for a run finds that run (tmp_run; with the member mark in the environment, only the member's own run).
Wrappers: the options of sudo, env, timeout, nice, exec, command, builtin, nohup, time, setsid, xargs, parallel and the other wrappers of WRAP (stdbuf, ionice,
chrt, taskset, flock, chroot, unbuffer, runuser, systemd-run, busybox, watch, doas, strace ...) are read from a table (WRAP_OPTS): an option that
takes a value takes the next word that is no redirection (sudo -u root, timeout -s KILL 5, env -u X, exec -a x), timeout's duration, flock's lock file, chroot's
root, chrt's priority and taskset's mask are no program (WRAP_POSITIONAL), and env -S STRING
is read as the words of STRING. An option the table does not know may take the next word or not, so the command is judged both ways (wrapper_readings). The -c string
of a shell is the first word past its options (bash -c -e STRING, -co errexit STRING); when the options cannot be read, every word after -c is read as a command.
Not seen: a script built by code (python -c ...), a program or a verb held in a variable, the output of a substitution handed to sh -c (`bash -c "$(echo qargi upgrade)"`).

Member sandbox (MEMBER SANDBOX below): the guard reads at each call whether the member sandbox holds the member, from the answers of its project (the hook
command's --project, else the project the lead's registry records for the run the call is made in). It holds unless the answers carry the owner's record
models.accept_no_sandbox.local.RUNTIME, exactly {by, at, reason}, for the runtime whose hook this is, and that record covers the write class only: a member of
the read-only class (its hook's --class, the run's class in the registry, or a read-only role among the roles of its hook) is always held. Answers that cannot be
read refuse every call. Under the sandbox a shell call (Bash, Monitor) passes only when its whole command is the envelope `TOOL/bin/qargi __box RUN <<'TAG'`,
a body and a last line TAG (one anchored pattern: TOOL the installed tool root as the card writes it, TAG QARGI_BOX and at most 32 letters, digits or _, no line
of the body equal to TAG, no NUL, at most MAX_COMMAND characters), and RUN is a run the lead's registry names as written, open, of that project, of one of the
member's roles and not of the write class for a read-only member. Then the body is judged as the command, with the clone as the directory (the rules above are
the second layer). Everything else is refused with the line to use. An envelope is checked the same way when the sandbox does not hold. Every member file
names its project and roles in its hook command (lib/agent.sh guard_command), and under a project the hook names a shell or file-tool call that finds no
run is refused, never judged as before. A hook command that names no project is an older member file: in a member's run (the member mark set) every call
of it is refused until the member is refreshed (HOOK_WITHOUT_PROJECT); without the mark the project is the registry's project of the run the call is made
in, and a call made in no run of the registry is judged as before.
Under the sandbox the file tools (Read, Grep, Glob, Edit, Write, NotebookEdit) reach only what the box shows (lib/member_sandbox.py visible): the path,
resolved as the rules above resolve it (~, variables, links; for Glob the directory its pattern starts in, below its path), must be one the member's
view of its run shows (the run the call is made in, else the run the path lies in or whose TMP it is, held to the same project, role and class), written
only in the clone (write class), OUT and TMP; a search tool with no path reaches the call's directory. A link swapped between this check and the tool's own
open of the path is not seen (a stated limit: the box holds the shell, the guard only checks the file tools' paths).
Codes: ten families of refusal carry a code of lib/refusals.json (class guard, exit 2), given back as `[CODE] ` before the sentence, which is the sentence it always was, and a
`  next:` line after it (GUARD_NEXT, the table of the codes and their next steps): ro-write-outside (a read-only run writes only OUT and TMP), ro-second-tree (a clone, an
init or a worktree made inside the clone), ro-env-restricted (a variable that decides what runs), member-push (a push, or reaching out), member-lead-verb (a qargi verb of the
lead's), member-run-record (the run's own record, or the run directory), and the four of the member sandbox: member-box-envelope (a shell command outside
its envelope, or a body that holds its closing line), member-box-run (an envelope or a file tool's path in a run the member may not work in: not named by the
registry, closed, of another project or role, of the write class for a read-only member, or not the run the call is made in), member-box-path (a file tool's
path the box does not show or let the member write, a path in no run, a call that names no path) and member-hook-stale (a hook command that names no
project, in a member's run). Every other refusal is the one line `qargi guard: ...`, as before (the answers of the project or the tool root the sandbox cannot
read, too).

Failure: the guard fails closed. Any unexpected exception ends in exit 2 with the reason on stderr. Input that is empty, is not
valid UTF-8 or is not JSON is refused (exit 2): the call cannot be read. Known limits outside this file: a hook that cannot start, exits other than 0 or 2, times out or prints invalid
JSON is a non-blocking error for the runtime and the action goes ahead, so agents/member.md sets `onFailure: "block"` and a `timeout` (a runtime that does not
enforce `onFailure` lets such a failure through), and the frontmatter hooks of a project-level agent file run only after the workspace is trusted: until then the
member runs without this guard."""
import collections, fnmatch, functools, itertools, json, os, re, shlex, stat, sys, time, types

SEPARATOR = re.compile(r"(&&|\|\||;|\||\n|(?<![<>&])&(?![>&]))")           # the separators, kept (re.split hands them back between the pieces); no \s* around them: a long run of blanks made that quadratic
NOCLOBBER_SEPARATOR = re.compile(r"(&&|\|\||;|(?<!>)\||\n|(?<![<>&])&(?![>&]))")
SUBST = re.compile(r"\$\(|`|[<>]\(")                       # command substitution and process substitution start a command of their own
HANDOFF_SUBST = re.compile(r"(?:marshal(?:\.sh)?[\"']*\s+[\"']*handoff|marshal_handoff\.py)[\"']*")   # `marshal handoff ... $(...)`: the substitution may produce --write, and splitting it off hides that
PROJECT_SET_SUBST = re.compile(r"project(?:\.sh)?[\"']*\s+[\"']*set[\"']*\s")   # `project set ... $(...)`: the substitution may produce a models path, and splitting it off hides that
AUDIT_SUBST = re.compile(r"packs_audit\.py[\"']*")   # `packs_audit.py ... $(...)`: the substitution may produce `store`, and splitting it off hides that
UNREADABLE = "$`{}*?[]"                                     # in a word: a variable, a substitution, a brace or a glob builds it, so the guard cannot read what it is
EXECUTED_ANSWERS = ("release", "test_command", "gates", "env", "upstream", "site", "backlog", "ci", "methodology_accepted", "verify", "render", "push_request", "task_check")   # the answers the lead later runs, passes to a process, fetches from or builds from (release site), or decides with (ci.not_gates takes a CI job out of the gate comparison, methodology_accepted a deviation out of the open ones, verify.environment is the environment the lead's whole-suite runs start under and a loosening of it takes the owner's words, render the owner's pinned key the render gate trusts and the broker's key and command it runs): a member may not set them (project set)
PROFILE_RUNTIME_PATH = re.compile(r"profiles|profiles\.[^.]+|profiles\.[^.]+\.runtime(?:\..*)?")   # profiles.<name>.runtime: which runtime a profile's member runs on (it selects among the runtimes the owner approved); a whole profile, or all of them, holds it
ROLE_TOOLS_PATH = re.compile(r"roles|roles\.[^.]+|roles\.[^.]+\.tools(?:\..*)?")   # roles.<role>.tools: what env apply installs and local prepare checks out; a whole role, or all of them, holds it
PUSH_ANSWER_PATH = re.compile(r"lead|lead\.push(?:\..*)?|branches|branches\.push_features|branches\.push_develop|branches\.develop_deploys")   # the push answers (lib/gated_answers.py PUSH_ANSWERS: lead.push.local, cloud, branch_pattern, merge and release, branches.push_features and push_develop) and the objects that hold them: what is pushed to origin without the owner being asked; a widening takes a plan token and the owner's words (lib/project.sh), a member changes none in either direction. lead.model, lead.effort, lead.context_window and branches.delete_merged stay open
TRAILER_BRANCH_PATH = re.compile(r"repo|repo\.long_lived(?:\..*)?")   # the branches whose commits no finish reads for an attribution line (lib/gated_answers.py TRAILER_ANSWERS; review and upstream, the others of the rule, are kept whole above and below), and the object that holds them. repo.url and repo.path stay open
IDENTITY_ANSWERS = ("git", "review")   # git.author (the author review apply gives the applied commits) and review.keep_author (keep the member's instead): the lead's, a member may not set them (project set)
PROJECT_VERBS = ("set", "unset", "init", "link", "unlink", "remove")  # the project verbs a member may not run (set, unset: the answers of the lead; init: the whole file; link, unlink: what a session loads; remove: the answers of a project)
XARGS_VALUE_OPTS = {"-I", "-J", "-a", "-d", "-E", "-L", "-n", "-P", "-s", "--arg-file", "--delimiter", "--max-args", "--max-procs", "--max-chars", "--process-slot-var"}   # take the next word
WRAP = {"sudo", "env", "command", "builtin", "exec", "nohup", "time", "timeout", "setsid", "xargs", "nice", "parallel", "sem", "stdbuf", "ionice", "chrt", "taskset",
        "flock", "chroot", "unbuffer", "runuser", "systemd-run", "busybox", "watch", "doas", "pkexec", "fakeroot", "setpriv", "unshare", "nsenter", "prlimit",
        "numactl", "cgexec", "strace", "ltrace", "valgrind", "xvfb-run", "dbus-run-session", "torsocks", "proxychains", "proxychains4", "catchsegv", "nocache",
        "chronic", "firejail"}
KEY_WHOLE = WRAP - {"sudo", "env", "command", "builtin", "exec", "nohup", "time", "timeout", "setsid", "xargs", "nice", "parallel"}   # wrappers whose words the key check also reads as their own arguments (its options can name a file; `stdbuf -oL stat KEY` was refused when stdbuf was the program)
WRAP_POSITIONAL = {"timeout", "flock", "chroot", "chrt", "taskset"}   # a word before the program that is no option: timeout's duration, flock's lock file, chroot's root, chrt's priority (when it is a number), taskset's mask
# The options of the wrappers (WRAP), per wrapper: (the options that take a value, in the next word or stuck to them: -u root, -uroot, --user=root;
# the options that take none; the options whose value, when there is one, is only ever stuck to them: xargs -i{}, sudo --preserve-env=LIST). An option
# in none of them is one the guard cannot read: whether it takes the next word is not known, so the command is judged both ways (wrapper_readings).
# `--` ends the options of each; timeout takes its duration, the first word after its options (after a `--` too), before the program; env -S STRING
# (--split-string and its abbreviations) is read as the words of STRING up to a \c (skip_wrappers); an option word with a redirection stuck to it
# (-u>/dev/null) is read as it is and as the shell cuts it (wrapper_readings); nice -N is the old spelling of nice -n N. An option whose value is
# optional and may be the next word is in none of them on purpose, so that both readings are judged: parallel's --max-lines and -l take the next word
# only when it is a number, and -i, --replace, -e and --eof take it when it is no option (xargs's options of those names take a value only stuck to
# them: the third column).
WRAP_OPTS = {
    "sudo": ({"-u", "--user", "-g", "--group", "-C", "--close-from", "-D", "--chdir", "-p", "--prompt", "-R", "--chroot", "-r", "--role", "-t", "--type",
              "-T", "--command-timeout", "-U", "--other-user"},
             {"-A", "--askpass", "-B", "--bell", "-b", "--background", "-E", "-e", "--edit", "-H", "--set-home", "-i", "--login", "-K", "--remove-timestamp",
              "-k", "--reset-timestamp", "-l", "--list", "-N", "--no-update", "-n", "--non-interactive", "-P", "--preserve-groups", "-S", "--stdin", "-s",
              "--shell", "-V", "--version", "-v", "--validate", "--help"},
             {"--preserve-env"}),                            # -h is --help alone and --host with a value: not readable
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
               "-c", "--command", "-h", "--help", "-V", "--version"}, set()),          # -c STRING: the string is read as the program word, and handed_strings reads it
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
ENV_SPLIT = re.compile(r"^(?:-[iv0]*S(.*)|(--s[a-z-]*)(=.*)?)$", re.S)   # env -S STRING, -iSSTRING, --split-string[=STRING] and its abbreviations (--s, --split): STRING is read as more words of env
NICE_NUMBER = re.compile(r"^-\d+$")                                          # nice -5: the old spelling of nice -n 5
WRITERS = {"rm", "rmdir", "touch", "mkdir", "chmod", "chown", "truncate", "tee", "patch", "unlink", "shred",
           "ex", "vi", "vim", "nvim", "ed", "rename", "sqlite3", "setfacl", "mkfifo"}      # the editors and the like write the files they are given
COPIERS = {"cp", "mv", "ln", "install", "rsync", "ditto"}   # the last argument is the destination
TARS = {"tar", "gtar", "bsdtar"}
INPLACE = {"sed", "perl"}                                   # with -i
GIT_WRITES = {"add", "commit", "apply", "am", "checkout", "switch", "reset", "rm", "mv", "stash", "merge", "rebase",
              "cherry-pick", "revert", "restore", "clean", "tag", "branch", "pull", "fetch", "init", "clone", "worktree",
              "notes", "update-ref", "config", "submodule", "update-index", "gc", "prune", "repack", "pack-refs", "replace", "filter-branch", "commit-tree",
              "write-tree", "mktag", "mktree", "fast-import", "read-tree", "checkout-index", "sparse-checkout", "maintenance", "mergetool",
              "update-server-info", "index-pack"}              # (rerere, pack-objects, commit-graph and multi-pack-index write by their arguments: git_mutates)
FD_NAME = r"\{[A-Za-z_][A-Za-z0-9_]*(?:\[.*?\])?\}"             # {fd} or {arr[i]} (the subscript may hold brackets and a blank, quoted in the command and bare in the words: {a[b[1]]}, {a["x y"]}, up to the first ]}) before a redirection operator: bash opens a descriptor and stores its number in the variable (or the array element)
REDIR = re.compile(r"^(?:\d*|&|" + FD_NAME + r")(?:>>|>\||<>|>)(.*)$")           # > >> >| <> &> &>> and N> N>> N>| N<> and {fd}>, the target stuck to it or in the next word
GIT_OUTPUT_DIRS = {"format-patch", "archive"}                    # git subcommands whose -o names where they write
GIT_NEW_TREE = {"clone": ("-o", "--origin", "-b", "--branch", "-u", "--upload-pack", "--depth", "--template", "--reference", "--reference-if-able", "--separate-git-dir", "-c", "--config",
                         "-j", "--jobs", "--shallow-since", "--shallow-exclude", "--filter", "--server-option", "--bundle-uri", "--revision", "--ref-format", "--object-format"),
                "init": ("-b", "--initial-branch", "--template", "--separate-git-dir", "--object-format", "--ref-format")}   # git clone and git init: the options that take a value (the next word, or glued: --depth=1, -bmain)
GIT_NEW_TREE_FLAGS = {"clone": {"-l", "--local", "-s", "--shared", "-q", "--quiet", "-v", "--verbose", "--progress", "-n", "--no-checkout", "--bare", "--mirror", "--tags", "--single-branch",
                                "--recursive", "--recurse-submodules", "--shallow-submodules", "--remote-submodules", "--dissociate", "--sparse", "--also-filter-submodules",
                                "--checkout", "--hardlinks", "--reject-shallow", "-4", "-6", "--ipv4", "--ipv6", "-h", "--help"},
                      "init": {"-q", "--quiet", "--bare", "--shared", "-h", "--help"}}   # and the ones that take none (--no-NAME takes none, whatever NAME is)

SKILL_VERBS = {"new", "import", "seal", "remove", "unlink", "link", "enable", "disable", "accept", "unaccept"}
SCRIPTS = ("qargi", "packs.sh", "discover.py", "cloud.py", "upgrade.sh", "marshal.sh", "feature.sh", "provider.py", "provider.sh",
           "memory.sh", "tierwrite.sh", "tierplan.py", "memplan.py", "packs_link.py", "project_link.py", "gated_answers.py", "project.sh", "packs_audit.py", "marshal_handoff.py", "linker.py", "render.py", "local_run.py", "local.sh", "release.sh", "release_sign.py",
           "agent.sh", "team.sh", "env.py", "env_apply.py", "branch.sh", "changelog.sh", "changelog_numbers.py", "upstream.sh", "backlog.sh", "backlog.py", "campaign.py", "ref.sh", "jsonplan.py",
           "install.sh", "install_record.py", "history.py", "history_write.py", "signoff.py", "suite.sh", "suite_queue.py", "suite_serve.sh", "suite_remote.py", "review.sh", "transfer.py",
           "capability.py", "research.py", "research_fetch.py", "packs_origin.py", "packs_txn.py", "packs_run_draft.py", "checkout_exclude.py", "refusal.py",
           "medium.py", "generator.py", "push_request.sh", "push_request.py", "finish_request.py", "task_check.py")
# the command and the scripts behind the refused verbs (packs_link.py is packs link|unlink, packs_audit.py store is skill accept|unaccept,
# capability.py is qargi capability, research.py and research_fetch.py are research, packs_origin.py, packs_txn.py and packs_run_draft.py
# are the acquisition, the library transaction and the draft import behind skill|tool import|update|seal, checkout_exclude.py writes the
# checkout's exclude file and packs_audit.py archive-plan|archive-apply moves a checkout's unmanaged files, refusal.py basis store|scratch writes the
# plan records of STATE/plans (its other verbs print or read): refused by name whether the file exists yet or not,
# marshal_handoff.py is marshal handoff: the shell verbs call them, and a member could call them directly with a hand-made inputs file;
# linker.py, the link engine packs_link.py calls, is packs link, render.py renders member definitions and runs the command a definition names,
# and install_record.py is the install engine install.sh runs: its uninstall and apply remove and relink what the install records list; review.sh is
# qargi review, transfer.py is qargi export and import and medium.py is qargi medium (its judge verbs are the lead's), read as AREA VERB)
OWN_ONLY = ("linker.py", "render.py", "env.py", "install.sh", "install_record.py", "history.py", "history_write.py", "signoff.py", "suite.sh", "suite_queue.py", "suite_serve.sh", "suite_remote.py", "medium.py", "generator.py")   # names a project may use too: only the file of the tool is the script (own_script)
# artifact.py is qargi artifact (import, show and list are the lead's, read as AREA VERB); a project may have a file of that name too
SCRIPTS, OWN_ONLY = SCRIPTS + ("artifact.py",), OWN_ONLY + ("artifact.py",)
# render_verbs.py is qargi render (every verb the lead's, read as AREA VERB); render_adapter.py is the broker command it runs, refused by name like
# the other helpers behind a refused verb
SCRIPTS = SCRIPTS + ("render_verbs.py", "render_adapter.py")
# owned_approval.py records and forgets the approved copy of runs.owned_refs for qargi project set, unset and remove
SCRIPTS = SCRIPTS + ("owned_approval.py",)
# attempts.py changes the lifecycle records of the runs for the verbs of qargi local (its reading commands stay open: ATTEMPTS_READ), and lib.sh, sourced, gives a shell the
# functions by which those verbs call it (lc) and write the registry; a project may have files of those names too
SCRIPTS, OWN_ONLY = SCRIPTS + ("attempts.py", "lib.sh"), OWN_ONLY + ("attempts.py", "lib.sh")
# run_owner.py changes which agent works in which run, and guard.py (qargi __guard) ties the two for whatever input it is given
SCRIPTS, OWN_ONLY = SCRIPTS + ("run_owner.py", "guard.py"), OWN_ONLY + ("run_owner.py", "guard.py")
# suite_env.py approved set and forget change the accepted declaration of verify.environment for qargi project; its other commands stay open
SCRIPTS, OWN_ONLY = SCRIPTS + ("suite_env.py",), OWN_ONLY + ("suite_env.py",)
# gate.py is qargi gate (only check is open, read as AREA VERB) and gate_merge.py the merge behind gate merge, refused by name whether the file exists yet
# or not; a project may have files of those names too
SCRIPTS, OWN_ONLY = SCRIPTS + ("gate.py", "gate_merge.py"), OWN_ONLY + ("gate.py", "gate_merge.py")
# grant.sh is qargi grant (only list and show are open, read as AREA VERB), grant.py the grant record and its verifier (verify only reads files), grant_ledger.py the
# use ledger and grant_cond.py the conditions of a use: the last two are refused in any use, by name whether the file exists yet or not; a project may have files of
# those names too
SCRIPTS, OWN_ONLY = SCRIPTS + ("grant.sh", "grant.py", "grant_ledger.py", "grant_cond.py"), OWN_ONLY + ("grant.sh", "grant.py", "grant_ledger.py", "grant_cond.py")
# lead.sh is qargi lead and lead_state.py the script behind lead state export|import and lead move-check (read as AREA VERB: state is the lead's, usage,
# compact-check and move-check only read); refused by name whether the file exists yet or not
SCRIPTS = SCRIPTS + ("lead.sh", "lead_state.py")
SCRIPTS, OWN_ONLY = SCRIPTS + ("prefs.py",), OWN_ONLY + ("prefs.py",)
# cred.sh is qargi credential (read as AREA VERB: setup stores the lead's write token and records the cloud lead's push grant, check only probes a token);
# refused by name whether the file exists yet or not
SCRIPTS = SCRIPTS + ("cred.sh",)
ROOT_SCRIPTS = ("install.sh",)                                       # of those, the ones at the top of the tool, not in its lib directory
# `python3 -m NAME` runs the same file when NAME.py is found in the tool's lib: from the directory the command runs in, or a PYTHONPATH set in front of it (module_calls).
# Known limit, by design: the scripts are recognized by the NAME the command gives. `python3 LINK` where LINK is a symlink to lib/linker.py or
# lib/render.py, a copy of them under another name, and `python3 -c 'import linker'` (with lib on the path) are not recognized. A check on the
# resolved path would catch only a link that already exists when the call is judged, not one made earlier in the same command line
# (`ln -s .../linker.py x && python3 x`), and an import can be spelled in too many ways (importlib, __import__, string joins) to read from
# the command text; a half check would suggest a guarantee the guard does not give. An interpreter's options are read as bash's and python's
# (read_options, for a file, a -c string and a program on the standard input alike): the value of -X, -W, -o, -O, --rcfile and source -p (-pDIR too)
# is skipped, bash's long names are read with one dash too while no short option came
# before them (-rcfile F, -norc; under sh, which may be another shell, such a word is not readable), a slash-less name after source -p DIR is looked
# up in DIR, and an option it does not know, a value the shell builds ($(..), ${..}, a backtick: unquoted it may be cut into more words or none), a
# value that reads as a redirection (a redirection between the option and its value, or a quoted value such as '<x': the words carry no quotes) or an
# option with a redirection stuck to it (-X>/dev/null) makes any word naming a script the script; an option of another shell that takes a value
# where bash has a flag of that letter is still read as the flag. A word after -c that reads as a redirection and holds a blank was one quoted word
# (bash -c "2>/dev/null qargi upgrade"): it is read as the -c string too, beside the reading as a redirection (shell_string, quoted_string). The options of the wrappers in front (sudo, env, timeout ...) are read from WRAP_OPTS.
# The guard is a best-effort check of the command text, not a sandbox: a form that the shell removes or builds and the guard cannot read is a known limit,
# listed below in 'Still not seen'. It is not the only barrier either: a member's git has no credentials (no home, no configuration, no ssh) and
# the push URL of the clone is disabled, so a push the guard missed still has nowhere to go.
# Still not seen, after those readings:
#   - a name the shell builds: a variable that holds the path (`P=.../install.sh; bash $P`), a for-loop over it, a glob (`bash .../inst*.sh`), a brace
#     (`bash .../{install,x}.sh`), a redirection glued to the name (`bash .../install.sh>/dev/null`), and a `{fd}>` redirection written before the file of a script that only its own file is (OWN_ONLY: `python3 {fd}>f .../install_record.py`); the named descriptor beside `qargi`, before or after it and the area, is read (FD_NAME);
#   - a plain variable as an option's value (`python3 -X $V dev FILE`): read as one word, while word splitting may make it none or several;
#   - a program on python's standard input (`python3 < .../install_record.py`, `python3 - < FILE`), and names that xargs brings from a file it reads
#     itself (`xargs -a LIST bash`);
#   - a module of the tool found another way (a PYTHONPATH that an earlier command exports or a variable builds, a name the shell builds after -m, `python3 -m pdb FILE`);
#   - a name looked up in PATH (`PATH=TOOL:$PATH . install.sh`: only the directory the shell is in is asked);
#   - interpreters the guard does not know: ash, rbash, busybox sh, pypy3, python3.13t, and a shell named by a variable ($SHELL);
#   - the bodies of a function defined in an earlier call and of an alias;
#   - a script that make or a script file runs (ssh is refused as a whole), and the program text of an interpreter (perl -e 'system(...)', awk's
#     system(), expect -c 'spawn ...');
#   - a program that is no wrapper to the guard (WRAP) in front of a lead-only verb or of git push;
#   - the commands parallel builds from its arguments when it is given none (`parallel ::: 'qargi upgrade'`, `parallel -q bash -c ::: 'qargi upgrade'`);
#   - a -c flag or its string that the shell builds (`bash -c $V 'qargi upgrade'`, `bash -$(echo c) 'qargi upgrade'`): the next word is not read as
#     the string;
#   - the string after a -c word with a substitution or a variable stuck to it: `bash -c$(true) 'qargi upgrade'` is refused only because the pieces of
#     the line are read for lead-only verbs; `bash -c$(true) -e '...'`, `bash -c$(true) -- '...'` and `bash -c${X} '...'` are not refused for them, and
#     none of these forms is refused for git push (`bash -c$(true) 'git push'`);
#   - a shell on a pipe under sh with a one-dash long name that holds a c (`echo 'qargi upgrade' | sh -norc`, also -rcfile, -restricted, -protected):
#     the word is taken as the -c flag, so neither the standard input nor a file is read as the program;
#   - `zsh -c -O 'qargi upgrade'` (in zsh -O is a flag, read here as bash's -O, which takes the string as its value) and `bash +c 'qargi upgrade'` (bash
#     runs the string; +c is not read as -c);
#   - a separator (; or a newline) inside a quoted word before the program (`X='a;b' qargi upgrade`, `env X='a;b' ...`, `sudo -p 'a;b' ...`,
#     `timeout -s 'a;b' 5 git push`, `sudo -p $'a\nb' -h host qargi upgrade`): the plain split cuts the line there and loses the program;
#   - a real redirection, then a quoted value that reads as a redirection, as the directory of source -p (`. -p 2>/dev/null '<x:ROOT' install.sh`: the
#     directory read is install.sh), and `. -p '<x' -p ROOT install.sh` (the second -p is read as the first one's directory, and ROOT is never looked
#     in); before a wrapper's program the same is read (wrapper_readings: `sudo -p 2> /dev/null '<x' qargi upgrade` is refused);
#   - source -p with an operator glued to it and a blank before its file (`. -p> /dev/null ROOT install.sh`, `. -p< /dev/null ROOT install.sh`): the
#     redirection's file is read as the directory, and ROOT is never looked in;
#   - a -p directory built by a substitution inside a substitution (`echo $(. -p $(echo ROOT) install.sh)`): the line is read whole too, but the text
#     of a substitution only cut at the substitution inside it, so `. -p` is read apart from install.sh and the directory it is looked up in;
#   - a shell on a pipe whose option value reads as a here-string or a here-document (`echo '...' | bash --rcfile '<<<x'`, also '<<x', '<<<', '<<',
#     and `bash --rcfile '<<<' <<< '...'`): the value is read as what feeds the shell its program, so the pipe or the real here-string is not read;
#   - a brace or a glob as an option's value (`python3 -X {dev,FILE}`, `python3 -X * dev FILE`): read as one word, while the shell makes it several;
#   - a variable inside an env -S string in the place of the program (`env -S '${P} upgrade'`): env expands ${P} itself, inside the outer quotes;
#   - a wrapper option the guard does not know is read as taking no word or one (wrapper_readings), not more (`sudo -Z a b c qargi upgrade`); and
#     under the read-only class the second reading is judged for lead-only verbs and pushes only, not for a write outside OUT (`sudo -Z x touch foo`);
#   - such an option whose value is a quoted bare operator (`sudo -h '<' qargi upgrade`, `sudo -h 2> /dev/null '<' qargi upgrade`): in both readings
#     the operator is read as a redirection that takes the program as its file, so the program is never read (an interpreter's script is still
#     found by its name).
# The reading errs the other way too: `bash -n .../install.sh` (a syntax check that runs nothing) is refused like a run of the script, and a command
# with four wrapper options the guard does not know (`sudo -h a -h b -h c -h d ls`) is refused, since each is read both ways one reading deeper
# and, as with shells, more than three readings deep are not followed; so is a segment with more than MAX_READINGS other readings (nine words that read
# as redirections after one option that takes a value: `sudo -p 1>/dev/null ... 9>/dev/null x ls`), which bounds the readings of one segment at
# 8 + 8^2 + 8^3. Like the rest
# of the shell reading it is a heuristic against a mistake, not a wall against a member that works to get round it; the local verify of the
# patches is the backstop.
MEMORY_VERBS = ("init", "move", "split", "merge", "copy")                          # qargi memory verbs that change a memory tier
MEMORY_READ = ("tiers", "check", "get", "lint")
PROVIDER_READ = ("", "list", "show", "effective", "require-barrier", "skills-dirs", "of", "layout", "require-skills", "launch", "addenda", "notes", "model", "runtimes", "reads-warning", "reads-ack", "reads-info")   # the provider verbs that only read (reads-ack and reads-info read models.reads_ack, which only the gated flows write); the rest, and any verb added later, change the definitions or run code (check, adapter-run)
BUILT_VERB_AREAS = {"skill", "tool", "packs", "discover", "project", "local", "cloud", "memory", "review", "capability", "medium", "generator"}   # a verb the shell builds in these is refused: one of the verbs that change something may be what it builds
ORIGIN_VERBS = ("update", "set-origin")                       # the skill|tool verbs that change a library pack from its origin (update, update --set-origin), refused beside SKILL_VERBS
GENERATOR_READ = ("", "list", "show", "lint")                 # the generator verbs that only read (lib/generator.py); any verb added later (import, seal, link, render) changes the library or spends
MEDIUM_READ = ("", "list", "show", "check", "lint")           # the medium verbs that only read (lib/medium.py); any verb added later (import, seal, link) changes the pack library
CAPABILITY_READ = ("", "list", "show")                        # the capability verbs that only read; need, interpret, decide, brief, close, supersede and any verb added later record or decide a need
ARTIFACT_READ = ("", "check")                                 # the artifact verb open to a member (lib/artifact.py reads no store in a member's run); import, show, list and any verb added later are the lead's
GATE_READ = ("", "check")                                     # the gate verb open to a member (lib/gate.py check reads a ledger key and writes nothing); run, merge, gc-subjects, key and any verb added later are the lead's
BUILT_VERB_AREAS = BUILT_VERB_AREAS | {"artifact", "grant", "lead", "credential"}
GRANT_READ = ("", "list", "show", "verify")                   # the grant verbs open to a member (they read a grant or the record file given them and write nothing); issue, sub, revoke, review, export, import, uses, key init and draft, and any verb added later, are the lead's
GRANT_FLAG = "--grant"                                        # the option that uses a grant in place of the owner's words: refused in any qargi verb, also abbreviated (--gra) or with a value
ONLINE ="--online"                                           # the option that lets a verb reach outside hosts: refused in any qargi verb, also abbreviated (--onl) or with a value
ONLINE_OPEN = {("discover", "search"), ("discover", "show"), ("packs", "outdated")}   # the open verbs that take it: a word the guard cannot read, or xargs, could bring it
ARCHIVE = "--archive-unmanaged"                               # packs check with it plans and moves a checkout's unmanaged files (packs_audit.py archive-plan|archive-apply)
ENV_LEAD = ("plan", "apply")                                   # the verbs of qargi env that run a project's commands (lib/env_apply.py)
MANAGED_VERBS = {("agent", "add"), ("agent", "rename"), ("project", "attach"), ("project", "adopt")}   # under --managed the registry of members and the repository of a project say whose the call is
LEAD_VERBS = {("local", "clean"), ("local", "close"), ("local", "prepare"), ("local", "reassign"), ("local", "verify"), ("agent", "remove"), ("project", "new"), ("project", "remove"), ("review", "apply"), ("review", "done"), ("review", "merge"), ("review", "save"), ("review", "widen"), ("team", "run")}   # the lead's runs and agents: `local clean --discard` removes another run with no token
ATTEMPTS_READ = ("check-tmp", "lock-match", "lock-check", "base-sha", "applied", "current", "clean-legacy-report", "clean-product", "product-matches", "verify-product",
                 "clean-check", "clean-check-discard", "clean-pending", "clean-outputs", "legacy-check", "saved-copy", "compare-input", "show", "gate")   # lib/attempts.py READ_COMMANDS: any command added later changes a run's record
MEMORY_NOTE = "propose it in your report"
MARSHAL_READ = ("status", "check", "handoff")                # handoff only reads; with --write it makes a file and is refused (skill_verb)
MARSHAL_SIGNING = {"key": "manages the marshal's signing key", "signers": "manages the marshal's allowed signers",
                   "resign": "signs a marshal record with the lead's key"}      # the verbs of the signed records, each refused with its own reason
MEMBER_MARK = "QARGI_MEMBER_RUN"                             # the variable `qargi local run` puts in a member's environment (marshal_refs.in_member_run reads it): setting or unsetting it is refused
FEATURE_OPEN = ("", "list", "status", "merge", "sync")       # the feature verbs that start, finish or verify nothing; status, merge and sync still renew the lead's own lease (check --renew), so what keeps a member from renewing it is the member mark (QARGI_MEMBER_RUN) and the run directory it works in, not this list (the rest writes, or is unknown)
BACKLOG_OPEN = ("", "list")                                 # the backlog verbs that only read: done moves an item out of the backlog file into the archive (the rest is unknown)
UPSTREAM_OPEN = ("", "review")                               # the upstream verbs that only read: status fetches into the lead's repository and sync moves a branch (the rest is unknown)
LEAD_BUILTINS = {"export", "declare", "typeset", "readonly", "local", "unset", "env", "read", "printf", "set", "let"}
MARSHAL_NOTE = "the lead changes the marshal; report it in your task output"
KEY_NOTE = "the signing key is the lead's alone; report it in your task output"
KEY_PREFIX = "marshal_"                                      # the lead's signing key and everything named like it in a credentials directory
KEY_PREFIXES = (KEY_PREFIX, "grantee_")                      # and the key of a grant (qargi grant key init makes credentials/grantee_LABEL_ed25519): both are read by no member
KEY_METADATA = {"ls", "stat", "test", "[", "[["}            # these only look at a file's existence and size, never at its content
KEY_RECURSIVE = {"cp", "rsync", "tar", "grep", "egrep", "fgrep", "rg", "ag", "find", "zip", "7z", "7za", "7zr"}   # a directory named to these is read whole
KEY_LINKERS = {"ln", "mv"}                                  # a link to the directory (or a move of it) makes the key reachable by a name the guard has not seen
LINK_FLAGS = re.compile(r"^-[A-Za-z]*[sl][A-Za-z]*$")       # cp -s, -l, -rs: a symbolic or hard link instead of a copy
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
SHELL_C = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
DESTRUCTIVE = {"rm", "rmdir", "shred", "unlink", "mv", "rename"}   # these also remove a directory that holds a protected one (rename moves its files away)
COPY_OVER = {"cp", "install", "rsync", "ditto"}             # a copy into a directory: over one above a protected location it can replace that location (copy_places)
EXTRACTORS = {"tar", "unzip", "curl", "wget"}              # write where an option says: any argument that names a protected path
FIND_ACTIONS = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls"}
MAX_COMMAND = 262144                                         # a longer command cannot be checked in the time the hook has, so it is refused
MAX_NESTED = 40                                              # substitutions inside substitutions, at most; the texts of nested ones hold each other, so the cost grows with the square of the depth
GLOB_DIRS = 4000                                             # directories looked into, in all, to expand a glob (glob_walk: the key checks, and the matches of a write glob); a pattern that needs more is refused
GLOB_LINKS = 4000                                            # symbolic links followed, in all, on that walk (the plain entries lead nowhere else, and only these cost a path resolved)
GLOB_ENTRIES = 100000                                        # directory entries read, in all, on that walk: the cost of a wide pattern (`/*/*/*/*/*/*` reads thousands of large directories), far above an ordinary tree
NAME_MAX = 255                                               # the longest name of a directory entry (readdir's d_name): a glob pattern that needs more characters than this matches no name (glob_matcher)
HOLD_DIRS = 20000                                            # directories looked into, in all, below the directories a call removes, moves or copies over, to find a project's skills or agents directory in one (holds_resource); more is refused
HARDLINK_WALK = 100000                                       # entries of a source tree read, in all, where a recursive copy goes over a directory that is there, to find a file of many names it writes into (copied_over); more is refused
BUDGET = 5.0                                                 # seconds from file screening or the start of judge(), checked in loops (tick): a hook killed at its timeout does not block
MAX_BRACE = 256                                              # words one brace expression may stand for; more is refused, not cut (the words past the cut would be unchecked)
MAX_BRACE_WORK = 20000                                       # brace words, in all, that one call may expand
_DEADLINE = [None]
_CLOCK = [time.monotonic]                                   # the clock the budget is counted on (judge sets the deadline, tick reads it); a test injects one it advances itself


class TooSlow(Exception):
    """The checks of one call took longer than BUDGET: the call is refused, as a hook that is killed would let it through."""


class TooManyBraces(TooSlow):
    """A brace expression that stands for more than MAX_BRACE words, or braces that together stand for more than MAX_BRACE_WORK: the call is refused."""


class TooManyItems(TooSlow):
    """parallel is given more than MAX_PARALLEL combinations of values, or xargs -I more than MAX_XARGS lines for a shell's -c string: each is a command
    line to read, and the ones past a cut would run unread, so the call is refused. The argument names the program."""


class TooManyValues(TooSlow):
    """The assignments of a line build a value from other variables longer than MAX_VALUE_LEN, or a word more than MAX_BRACE readings through the variables
    it holds (a chain that doubles the values at every step): the call is refused, as the words past a cut would be unchecked. (A name given more than MAX_VALUES values is no refusal: it is unknown.)"""


class XargsUnjoined(TooSlow):
    """An xargs command that quoted or escaped separators cut into pieces could not be read whole (xargs_joined): past MAX_XARGS pieces, or with quotes the
    guard cannot pair. The call is refused; the text says which."""


class TooNested(TooSlow):
    """Substitutions nested more than MAX_NESTED deep: the texts inside them, each holding the next, cost more than the time a hook has."""


class TooBroad(TooSlow):
    """A glob in a word would need more directories looked into than GLOB_DIRS, links followed than GLOB_LINKS or entries read than GLOB_ENTRIES to be
    expanded (`cat /*/*/*/*/*/*`, glob_walk): the call is refused, not expanded. Its text says which bound the glob passed."""


class TooDeep(TooSlow):
    """A directory a command removes, moves or copies over holds more directories than HOLD_DIRS (in all, for one call), or one the guard cannot read
    (unreadable), so the guard cannot look through it for a project's skills or agents directory (holds_resource): the call is refused."""
    def __init__(self, text, unreadable=False):
        super().__init__(text)
        self.unreadable = unreadable


def member_kept_answer(path):
    """Why a member may not set the answer at the dotted PATH with qargi project set (the models answers, EXECUTED_ANSWERS, runs, packs,
    IDENTITY_ANSWERS, profiles.<name>.runtime and roles.<role>.tools, whole or below it, and the push answers with the objects that hold them,
    PUSH_ANSWER_PATH, and repo.long_lived with repo, TRAILER_BRANCH_PATH), or None when it may. The one predicate of the answers the
    guard keeps from a member: the plan of qargi lead state import (lib/lead_state.py answer_changes) shows the value of each such answer an import
    adds or changes."""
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
    """True when a command (the text between separators) has the pattern word and, after its first occurrence, a command substitution (`handoff ... $(...)`).
    The first occurrence is the one with the most text after it, so this is what the pattern word followed by [^;&|\\n]* and a substitution said, in one pass and
    not one scan of the rest of the command per occurrence (a long run of the word took minutes)."""
    for chunk in re.split(r"[;&|\n]", text):
        m = word.search(chunk)
        if m and SUBST_START.search(chunk, m.end()):
            return True
    return False


GIT_PLACE_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")   # the variables that say which repository, tree, index or object store a git command changes
PLACES_EXPORTED = [True]                                     # judge an export of those variables here (not for a read-only member: it refuses any GIT_ assignment itself, ro-env-restricted, and that is the reason it names)
GIT_PLACE_ASSIGN = tuple(n + "=" for n in GIT_PLACE_ENV if n != "GIT_WORK_TREE")                         # (GIT_WORK_TREE has its own list: trees)
GIT_VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env")   # git's global options that take the next word
GIT_PUSHERS = {"push", "send-pack", "http-push", "send-email", "imap-send", "cvsexportcommit", "daemon", "instaweb"}   # the git subcommands that publish (send-email and imap-send mail the patches out, cvsexportcommit commits to a CVS checkout, daemon and instaweb serve the repository); `p4 submit` is judged with them (git_words_refusal)
GIT_PUSH_PROGRAMS = {"git-push", "git-send-pack", "git-http-push", "git-receive-pack", "git-send-email", "git-imap-send", "git-cvsexportcommit", "git-daemon", "git-instaweb"}   # and the programs behind them, run by their own name
# the git configuration keys that make git run a program, read another configuration file, or give a command or a remote another name: refused in
# `git -c KEY=V`, `--config-env KEY=V` and every `git config` that writes one (one list; git reads the section and the key whatever their case)
GIT_RUNS_CODE = re.compile(r"^(?:alias\..*|include(?:if\..*)?\.path|core\.(?:pager|editor|fsmonitor|hookspath|sshcommand|askpass|gitproxy|alternaterefscommand|worktree)|"
                           r"diff\.external|pager\..*|sequence\.editor|credential\..*|gpg\..*|filter\..*|diff\..*\.(?:command|textconv)|merge\..*\.driver|"
                           r"(?:diff|merge)tool\..*\.cmd|submodule\..*\.update|uploadpack\..*|receivepack\..*|url\..*\.(?:insteadof|pushinsteadof)|"
                           r"remote\..*\.(?:receivepack|uploadpack|vcs|url|pushurl)|protocol\.(?:ext\.)?allow)$", re.I)
GIT_ENV_RUNS_CODE = re.compile(r"^(?:GIT_CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+|PARAMETERS|GLOBAL|SYSTEM)|GIT_EXEC_PATH|GIT_SSH(?:_COMMAND)?|GIT_PROXY_COMMAND|GIT_ASKPASS|GIT_EXTERNAL_DIFF|"
                               r"GIT_PAGER|GIT_EDITOR|GIT_SEQUENCE_EDITOR)$")
GIT_RUNS_ARGS = ("submodule", "bisect")                     # git subcommands with a verb that runs the command after it (submodule foreach, bisect run)
# git subcommands with an option whose value is a command git runs through the shell (git_command_option): the program on the other side of a fetch
# (--upload-pack, -u of clone and ls-remote), of git archive --remote (--exec), and the pager git grep opens the files in (-O, --open-files-in-pager)
GIT_COMMAND_OPTIONS = {"fetch": ("", ("--upload-pack",)), "pull": ("", ("--upload-pack",)), "clone": ("u", ("--upload-pack",)),
                       "ls-remote": ("u", ("--upload-pack",)), "archive": ("", ("--exec",)), "grep": ("O", ("--open-files-in-pager",))}
GIT_GREP_VALUES = "ABCefm"                                   # git grep's short options that take a value (the rest of the cluster or the next word)
POSITIONAL = re.compile(r"\$(?:[@*0-9]|\{[@*0-9]+\})")       # a shell's positional parameters: what sh -c STRING NAME ARGS... is handed after the string
REMOTE_CHANGES = ("add", "set-url", "remove", "rm", "rename", "set-branches", "set-head")
def remote_operand(w):
    """True when the word names a place on another host (host:path, user@host:path, [::1]:path, rsync://host/m), not a local path or an option's text. Not a
    regular expression: an optional user@ in front of a host made one quadratic on a long run of at signs."""
    head, colon, _ = w.partition(":")
    return w.startswith("rsync://") or bool(colon and head and "/" not in head and not head.isspace() and not re.search(r"\s", head))


def git_global(rest, redirs=False):
    """([(option, value)], k): the global options of a git command line (-C DIR, -c K=V, --work-tree=D, --no-pager ...) and the index in rest of the subcommand
    (len(rest) when there is none). value is None for an option with none. redirs: skip a redirection where an option or the subcommand goes (never an
    option's value); a word shaped like one is then never the name of a subcommand."""
    opts, k = [], 0
    while k < len(rest) and (rest[k].startswith("-") or (redirs and is_redirection(rest[k]))):
        t = rest[k]
        if not t.startswith("-"):                  # a redirection where an option or the subcommand goes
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


BRACE_WORD = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")    # a brace expression bash expands into several words ({push,x}, {a..c}); {} and {x} stay one word


def brace_words(words):
    """The words that bash may expand into several by a brace expression (BRACE_WORD), past the assignments (bash expands none in an assignment in front of
    a command). The words carry no quotes, so a quoted brace counts too (fail closed)."""
    return [w for w in words if BRACE_WORD.search(w) and not assignment(w)]


def builds_word(w):
    """True when a variable or a substitution takes part in the word, so the guard cannot read what it stands for."""
    return "$" in w or "`" in w


def online_word(w):
    """True when the word is --online, with a value (--online=1) or abbreviated as a parser of long options takes it (--onl, down to --o)."""
    return w == ONLINE or w.startswith(ONLINE + "=") or (len(w) > 2 and w.startswith("--") and ONLINE.startswith(w))


def grant_word(w):
    """True when the word is --grant, with a value (--grant=ID) or abbreviated as a parser of long options takes it (--gran, --gra, --gr; --graph is another option)."""
    base = w.split("=", 1)[0]
    return base == GRANT_FLAG or (len(base) > 3 and base.startswith("--gr") and GRANT_FLAG.startswith(base))


def archive_word(w):
    """True when the word is --archive-unmanaged, with a value, abbreviated (--arch, down to --a) or any longer --archive... spelling."""
    base = w.split("=", 1)[0]
    return base.startswith("--archive") or (len(base) > 2 and base.startswith("--") and ARCHIVE.startswith(base))


def git_refusal(pre, rest, braces=True):
    """The reason a git command line (pre: the words before git, with the assignments in front of it; rest: the words after) publishes, reaches out under another
    name or runs a program a member names, or None. Only the subcommand counts: the first word after the global options (`git commit -m push` is no push).
    A redirection between git and its subcommand is no word of the command (`git 2>/dev/null push` is a push): the words are read without them, and as
    written too, where a quoted word that looks like a redirection is the value of an option (`git -C '>x' push`): both readings are judged. braces: as
    program_blocked takes it."""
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
    """The reason the words of git SUB set an option whose value is a command git runs through the shell (GIT_COMMAND_OPTIONS: --upload-pack, the -u of
    clone and ls-remote, --exec of archive, -O and --open-files-in-pager of grep with a value), written out, stuck in a cluster or abbreviated as git's
    option parser takes a long option (a unique start of it), or None. --receive-pack (send-pack, push) publishes anyway. grep's -O takes its value only
    stuck to it (-Oless): -O alone opens the files in the configured pager."""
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
    """The keys git clone ARGS sets with -c / --config KEY=VALUE (the value the next word, after = or glued to -c, also at the end of a cluster of short
    options; the long option abbreviated as git's option parser takes it): git sets them in the new repository before the fetch, so the clone uses them."""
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
    """The reason git run through xargs (pre: the words before git, an xargs among them) may take its subcommand, or the verb that makes git remote, svn or p4
    publish or change a remote, from xargs's input, or None. xargs appends its input after the words it is given, and with a replacement string (-I, -J, -i,
    --replace) puts it in every word that holds the string: with no subcommand written out (only global options, or none), or with the replacement in the
    subcommand or in a global option or its value (global_words: the words between git and its subcommand; -c @ can set an alias or a program), or one the
    guard cannot read (xargs_replace_of gives ""), which may stand in any word, the subcommand comes from the input and could be push. git remote with no verb
    written out could be given add or set-url, and git svn or git p4 with no verb, or a replacement in their words, dcommit or submit (refused in any word).
    A subcommand with an option or a verb that runs a command (GIT_STRING_OPTIONS: rebase --exec, difftool --extcmd, filter-branch --*-filter; GIT_RUNS_ARGS:
    submodule foreach, bisect run) is refused with the input appended (no replacement string) or a replacement in any of its words."""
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
        # xargs appends its input after the words (no replacement string), or puts it where the string is: an option or a verb of these runs a command it
        # names (rebase --exec, difftool --extcmd, filter-branch --*-filter, submodule foreach, bisect run)
        return ("git %s through xargs with the input appended, or with a replacement string in its words, takes from the input an option or a verb that runs a "
                "command (rebase --exec, difftool --extcmd, filter-branch --*-filter, submodule foreach, bisect run), which could be git push, and is not "
                "available to an agent; write the command out on the line" % sub)
    head = args[:args.index("--")] if "--" in args else args     # the words before --: xargs's input put after a -- is no option
    if sub in GIT_COMMAND_OPTIONS and (rep is None and "--" not in args or rep == "" or rep and any(rep in a for a in head)):
        return ("git %s through xargs with the input appended (and no -- before it), or with a replacement string in its options, takes from the input an "
                "option that runs a command (--upload-pack, -u, --exec, -O), which could be git push, and is not available to an agent; put -- before the "
                "input, or write the words out" % sub)
    if sub in ("svn", "p4") and (not nonopt or (rep and any(rep in a for a in args))):
        return ("git %s through xargs with no verb written out, or with a replacement string in its words, takes its verb from the input, which could be %s, "
                "and is not available to an agent; write the verb out on the line" % (sub, "dcommit" if sub == "svn" else "submit"))
    return None


CONFIG_VALUE_OPTS = {"--file", "-f", "--blob", "--type", "-t", "--default", "--comment", "--value", "--url"}   # git config options that take the next word
CONFIG_VERBS = {"set", "get", "list", "unset", "rename-section", "remove-section", "edit"}       # the subcommands of git config (2.46): a key always has a dot
CONFIG_ANY = {"--edit", "-e", "--rename-section", "edit", "rename-section"}                       # can make any key: an editor on the file, a section renamed to alias


def config_written(args):
    """The keys `git config ARGS` writes: the key of set, --add, --replace-all or NAME VALUE; [] for a read (--get, --list, a key alone), an unset or a section
    removed; None when it can make any key (--edit, a section renamed)."""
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
    """The reason `git config ARGS` writes a key in GIT_RUNS_CODE (in any scope or file), one a variable or xargs brings, or any key, or None."""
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
    """The reason the program toks[i] of a segment's words publishes or reaches out (gh, ssh, git push, rsync to a host, a shell string that does), or None.
    braces False: the words are those of a fragment of the plain cut (fragments), which the shell never runs as a command of its own, so a brace in them is
    not read as an expansion; the cut as the shell cuts it reads the real words."""
    prog = os.path.basename(toks[i])
    rest = toks[i + 1:]
    if depth and POSITIONAL.search(toks[i]):                    # sh -c '"$@"' _ git push: the words handed after the string are the command
        return ("a program word that a shell's positional parameters build (%s) in a command line handed to a shell runs the words handed after the string, "
                "which could be git push or a lead's verb, and is not available to an agent; write the command out in the string" % toks[i])
    braced = brace_words(toks[:i + 1]) if braces else []
    if braced:                                                   # {git,push}, env {git,push}, sudo -u {root,git} push: the program and its words are the expansion's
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
    if prog in ASSIGN_BUILTINS and PLACES_EXPORTED[0]:           # export GIT_DIR=...: every later git command of the shell would change that repository, which the guard reads per command only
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
    """The reason the command line publishes or reaches out (program_blocked of every command of every cut, and of what each hands a shell), or None. braces
    False: the line is one that a fragment of a word handed on (fragments), whose braces are not read as expansions (program_blocked)."""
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
        for text, readable, _ in handed_strings(seg) + program_strings(command, seg) if depth < 3 else ():    # a command line an option, a wrapper or a variable hands a shell (split --filter, watch ...), and what a program text runs
            for t in with_assigned(text, line_assignments(command)) if readable else ():   # with the values the line gives its variables
                for p in as_programs(t):
                    why = blocked(p, depth + 1, whole)
                    if why:
                        return why
        readings = wrapper_readings(seg) if depth < 3 else []
        if len(readings) > MAX_READINGS:                        # bounded as bash_skill_refusal bounds them: a reading past the bound could hold the push
            return ("a command whose wrapper options can be read in more than %d ways (options the guard cannot read, values that read as redirections) "
                    "could run git push, ssh or gh in a reading the guard does not follow and is not available to an agent; write the command with fewer "
                    "of them or in parts" % MAX_READINGS)
        for alt in readings:                                    # a wrapper's option the guard cannot read may take the next word: that reading
            why = blocked(alt, depth + 1, whole)                    # too, also when this one has no program (timeout -s '<' 5 git push: '<' read as a redirection takes 5)
            if why:
                return why
    for _, ps in passes(command):
        for n, p in enumerate(ps):
            toks, i = parsed(p.text)
            joined = xargs_joined(ps, n, toks, i)
            if joined is not None:                               # xargs cut from its replacement or program by a quoted separator (`xargs -I'v;' git 'v;'`): the command read whole as well
                why = blocked(joined, depth)                         # (the separators inside the quote are gone from the joined text, so the reading ends)
                if why:
                    return why
            if depth >= 3:                                       # a shell fed its program on its standard input or in a file the line writes: the text the line shows is read again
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
    """text with every $'...' (ANSI-C quoting: the shell decodes \\n, \\xHH, \\NNN, \\uHHHH ...) written as the plain single-quoted string it stands for, and
    $"..." as "...": a word quoted so (git $'push') is the word it decodes to for every check that reads the words. A $' inside a quote is no
    ANSI-C quote and is left. One pass over the text."""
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
            k += 1                                           # $"..." is "..." (a translated string)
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
    """Append to buf what the character at text[k] stands for in an ANSI-C string (a backslash escape: \\n, \\xHH, \\NNN, \\uHHHH, \\cX ...; else the
    character itself) and return the index after it."""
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
    """text with its backslash escapes decoded as an ANSI-C string decodes them (what echo -e, printf and %b print for them)."""
    if "\\" not in text:
        return text
    buf, k = [], 0
    while k < len(text):
        k = escape_at(text, k, buf)
    return "".join(buf)


@functools.cache
def split_words(seg):
    """shlex.split of one segment, cut once per text (the checks of a call all ask); raises ValueError for an unbalanced quote."""
    return tuple(shlex.split(ansi_c(seg)))


QUOTED_LEAD = re.compile(r"\[[\\'\"$`]|\\[!^]|['\"][!^]")   # a [ whose next character is escaped, quoted or expanded, or an escaped or quoted ^ or !
_QUOTED_LEAD = [False]                                       # a text of this call holds one (QUOTED_LEAD): a bracket's leading ^ or ! may be a literal (glob_readings)


def note_quoted_lead(seg):
    """Mark the call when the text seg holds a bracket whose first character the shell may take as a literal (QUOTED_LEAD): the words carry no backslash or
    quote, so `[\\^a]` and `['!'a]`, the set of ^ (or !) and a for bash, reach the guard as `[^a]` and `[!a]`, its negation; glob_readings then reads such a
    bracket both ways for every word of the call. Every text the guard takes words from passes here (_parsed, lex), before any of its words is matched."""
    if not _QUOTED_LEAD[0] and ("\\" in seg or "'" in seg or '"' in seg or "$" in seg or "`" in seg) and QUOTED_LEAD.search(ansi_c(seg) if "$'" in seg else seg):
        _QUOTED_LEAD[0] = True


def tokens(seg):
    try:
        toks = list(split_words(seg))
    except ValueError:                                       # an unbalanced quote (a substitution cut out of a quoted string): the words with the quotes taken off
        toks = re.sub(r"[\\'\"]", "", ansi_c(seg)).split()
    return toks


KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "(", "coproc"}   # a command follows them
LEADING_REDIR = re.compile(r"^(?:\d*|&|" + FD_NAME + r")(?:<<<|<<-?|<>|>>|>\||>&?|<&?|&>>?)")
BARE_REDIR = re.compile(r"^(?:\d*|&|" + FD_NAME + r")(?:<<<|<<-?|<>|>>|>\||>&?|<&?|&>>?)$")           # the operator alone: its target is the next word


def wrapper_option(w, t):
    """How many next words the option word t of the wrapper w takes as its value (0 or 1), or None when the guard does not know the option (WRAP_OPTS)."""
    values, flags, glued = WRAP_OPTS[w]
    if "<" in t or ">" in t:                                 # -u>/dev/null: the shell takes the redirection off, a quote would keep it (wrapper_readings)
        return None
    if t == "--" or t in flags or (w == "nice" and NICE_NUMBER.match(t)):
        return 0
    if t.startswith("--"):
        name, eq, _ = t.partition("=")
        if name in values:
            return 0 if eq else 1
        return 0 if name in glued else None
    for j, c in enumerate(t[1:], 1):                         # a cluster of short options (-Eu root, -0r): a letter that takes a value ends it
        o = "-" + c
        if o in values:
            return 0 if t[j + 1:] else 1
        if o in glued:
            return 0
        if o not in flags:
            return None
    return 0


def split_string(text):
    """The words env -S makes of its string: \\_ is a blank, \\c outside quotes ends the string, quotes are read as the shell reads them (an unbalanced one:
    the words with the quotes off)."""
    k, quote = 0, ""
    while k < len(text):
        c = text[k]
        if c == "\\" and not quote and text[k + 1:k + 2] == "c":
            text = text[:k]
            break
        if c == "\\" and (quote != "'" or text[k + 1:k + 2] in ("\\", "'")):
            k += 1                                           # an escaped character (in single quotes only \\ and \' are escapes)
        elif c in "'\"" and quote in ("", c):
            quote = "" if quote else c
        k += 1
    text = text.replace("\\_", " ")
    try:
        return shlex.split(text)
    except ValueError:
        return re.sub(r"[\\'\"]", "", text).split()


def assignment(t):
    """True when the word t sets a variable (VAR=x, X=/usr/bin/timeout) and is not a program or an option: an = before any slash."""
    return "=" in t.split("/")[0] and not t.startswith("-")


def skip_wrappers(toks):
    """(the index of the program, the indices of the wrapper options the guard cannot read, the indices of the options whose value may be a word that reads
    as a redirection): past assignments (VAR=x), wrappers (sudo, env, time ...), their options and the values those take (WRAP_OPTS; a value is the next
    word that is no redirection), timeout's duration, the keywords a command can follow (then, do, !) and redirections written before the program (> f,
    2>&1). An option of a wrapper that WRAP_OPTS does not name is read as taking no value and its index is returned, so that the other reading is judged
    too (wrapper_readings). An option that takes a value and is followed by a word that reads as a redirection (sudo -p '< ', env -u '<x': the words carry
    no quotes, so a quoted value looks like one) is read with the value past it, and its index is returned, so that the readings where that word, or a
    later one that reads as a redirection too, is the value are judged too (wrapper_readings). Only a word that is no assignment names a wrapper, and a
    `--` after timeout's options leaves its duration still to come. toks is changed in one way: env -S STRING (-iS, --split-string, --s, -S>FILE STRING) is
    replaced by the words of STRING, which env reads as more of its own words."""
    i, w, unread, valued, duration, opts = 0, None, [], [], False, True
    while i < len(toks):
        t = toks[i]
        if w and opts and t.startswith("-") and len(t) > 1:
            m = ENV_SPLIT.match(t) if w == "env" else None
            if m and m.group(2) and not "--split-string".startswith(m.group(2)):
                m = None                                         # another long option of env (--s is --split-string alone: no other starts with s)
            if m:
                text = (m.group(1) or None) if m.group(2) is None else (m.group(3)[1:] if m.group(3) else None)
                keep, end = [], i + 1
                if text and LEADING_REDIR.match(text):          # -S>/dev/null STRING: the redirection glued to -S is a word of its own, the string is the next
                    keep, text = [text], None
                if text is None:                                 # the string is the next word that is no redirection
                    j = past_redirections(toks, i + 1)
                    keep, text, end = keep + toks[i + 1:j], (toks[j] if j < len(toks) else ""), j + 1
                toks[i:end] = keep + split_string(text)
                i += len(keep)
                continue
            n = wrapper_option(w, t)
            if n is None:
                unread.append(i)
            elif n and i + 1 < len(toks) and is_redirection(toks[i + 1]):
                valued.append(i)                                 # -p '< ': a quoted value that reads as a redirection; the other reading is judged too
            if t == "--" and w == "timeout" and not duration:
                opts = False                                     # timeout -- 5s PROGRAM: the duration still comes first
            elif t == "--":
                w = None                                         # the end of the wrapper's options
            i = past_redirections(toks, i + 1) + 1 if n else i + 1
        elif LEADING_REDIR.match(t):
            i += 2 if BARE_REDIR.match(t) else 1
        elif w in WRAP_POSITIONAL and not duration and (w != "chrt" or t.isdigit()):     # chrt's priority is optional (chrt -o CMD) and a number
            duration, i = True, i + 1                            # timeout DURATION PROGRAM: the duration is no program (5, 5s, 0.5m); flock FILE, chroot DIR, chrt PRIO, taskset MASK
        elif assignment(t) or os.path.basename(t) in WRAP or t.isdigit() or (t.startswith("-") and i) or t in KEYWORDS:
            if os.path.basename(t) in WRAP and not assignment(t):    # X=/usr/bin/timeout is a variable whose value names a wrapper, not the wrapper
                w, duration, opts = os.path.basename(t), False, True
            i += 1
        else:
            break
    return i, unread, valued


GLUED_SHELL = re.compile(r"^([^<>]+)([<>].*)$", re.S)     # a program word with a redirection glued to it


def parsed(seg):
    """(the words of a segment without what the grammar puts around a command, the index of its program): _cmd_tokens and skip_wrappers, once per text (every check
    asks). The list is shared: not to be changed."""
    toks, i, _, _ = _parsed(seg)
    return toks, i


def _parsed(seg):
    """_parsed_text of seg, the text noted for a bracket whose first character may be a literal (note_quoted_lead) on every call, cached or not."""
    note_quoted_lead(seg)
    return _parsed_text(seg)


@functools.cache
def _parsed_text(seg):
    """parsed() with the indices of the wrapper options the guard cannot read and of those whose value may be a word that reads as a redirection
    (skip_wrappers), once per text."""
    toks = list(_cmd_tokens(seg))
    i, unread, valued = skip_wrappers(toks)
    m = GLUED_SHELL.match(toks[i]) if i < len(toks) else None
    if m and (os.path.basename(m.group(1)) in SHELLS or m.group(1) in SOURCES):
        toks[i:i + 1] = [m.group(1), m.group(2)]               # bash<<<TEXT, sh<FILE: the redirection glued to the program is a word of its own for the shell
    return toks, i, tuple(unread), tuple(valued)


MAX_READINGS = 8                                             # other readings of one segment, at most (wrapper_readings); a segment with more is refused (bash_skill_refusal)


def wrapper_readings(seg):
    """The other commands a segment may run when a wrapper's option the guard cannot read (skip_wrappers) takes the next word as its value: the words with
    the first such option and the next word that is no redirection taken out. An option word with a redirection glued to it (sudo -u>/dev/null
    root) is the option and the redirection, as the shell cuts it when the < or > is not quoted: the other reading is the word cut there. The words are
    joined as a shell reads them back (rejoin), so that a word with a blank (the text of a here-string) stays one word. An option that takes a value and is
    followed by words that read as redirections (sudo -p '< ', exec -a '>x', sudo -p 2> /dev/null '<x') may have any of them, quoted, as its value, and
    the others are real redirections: for every such option, and for each of those words up to the first word that is no redirection (a bare operator is
    passed with its file), one reading is the words with the option and that word taken out. Each reading is judged as a segment of its own, so each further
    such option is read both ways too, one reading deeper. The list is cut at MAX_READINGS + 1: a segment with more is refused (bash_skill_refusal)."""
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
    """Words joined into a command text the plain split cuts into the same words: a word with a blank, a quote, a backslash (pw\\ would escape the blank
    after it), a ; | & (the plain cut and the shell's would cut the word there: `env -u '<x' -u 'a;b' git push` read `b git push` as a command), a # that
    starts it (the shell's cut would read a comment) or no character at all is put in double quotes (a backslash and a double quote in it escaped; a $ or
    a backtick left as it is, so that what would expand is still read as expanding), the rest as it is."""
    out = []
    for w in words:
        if not w or re.search(r"[\s'\"\\;|&]", w) or w.startswith("#"):
            w = '"' + w.replace("\\", "\\\\").replace('"', '\\"') + '"'
        out.append(w)
    return " ".join(out)


FD_REDIR_WORD = re.compile("^" + FD_NAME + r"[<>]")


@functools.cache
def _cmd_tokens(seg):
    """The words of a segment, without what the grammar puts around a command: the ( stuck to the first word or to the first word after the keywords a
    command follows (`! (CMD)`, `then (CMD)`, `time (CMD)`, `( (CMD) )`), a case pattern (x)), and the ) that closes
    a group or a substitution stuck to the last. Cut once per text (a command is asked about by several checks)."""
    toks = tokens(seg)
    if toks[:1] == ["function"]:                             # function NAME { ...
        toks = toks[2:]
    elif toks[:1] and toks[0].endswith("()"):                # NAME() { ...
        toks = toks[1:]
    if toks:
        toks[0] = toks[0].lstrip("(")
        if not FD_REDIR_WORD.match(toks[0]) and not BRACE_WORD.match(toks[0]):   # {fd}>f is a redirection and {git,push} a brace expression: a { opens a group only as a word of its own
            toks[0] = toks[0].lstrip("{")
        if not toks[0]:
            toks.pop(0)
        j = 0                                                # the ( of a subshell after the keywords a command follows: ! (CMD), then (CMD), time (CMD), { (CMD); }, ( (CMD) )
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


# --- reading a Bash command: the plain split (see segments)

def unescape_backticks(text):
    """The command a pair of backticks holds: the shell reads a backslash before a backtick, a backslash or a dollar sign in it as the plain character."""
    return re.sub(r"\\([`\\$])", r"\1", text)


def substitutions(text, depth=0):
    """The texts inside every $( ), <( ), >( ) and pair of backticks of a command line (nested ones too): each is a command of its own. Quotes are not
    read (a ) in a quoted string ends a text early, which only adds pieces), and a text that is never closed runs to the end. One pass: the parentheses
    are counted on a stack."""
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
    if depth < 8:                                            # a pair of backticks inside a pair, written \`...\`, is found once it is unescaped
        out += [t for o in list(out) if "`" in o for t in substitutions(o, depth + 1)]
    return out


Piece = collections.namedtuple("Piece", "text top chained piped frag", defaults=(False,))   # top: a plain cd here, if it is one, changes the directory of what follows if the command before it in its && chain ran (see pieces()); chained: it follows an &&; piped: it follows a | (its standard input is the output of the piece before it); frag: a fragment of a word (see pieces())
SEQUENCE = ("", ";")                                         # separators after which a command runs whatever came before (a newline strips to "")
KEYWORDS_OPEN, KEYWORDS_CLOSE = ("if", "while", "until", "for", "select", "case"), ("fi", "done", "esac")


def subst_cut(text):
    """text with the start of every substitution replaced by `;` (the line cut at them), and where: the position in the new text of each replaced
    character, with 1 for the start of a command of its own and -1 for the backtick that closes a pair."""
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
    """The quote ('', "'" or '"') that is open at the end of text, given the one open at its start."""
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


SHELL_CUT_HINT = re.compile(r"['\"\\`#]|\$[({\[]|[<>@!+*?]\(|<<")   # what makes the cut of shell_cut differ from the plain one (passes reads it only then)
WORD_BREAK = " \t\n;&|()<>"                                       # shell_cut: the characters after which a # starts a comment
SCAN_WORD = re.compile(r"(?:[^\s;&|()<>'\"\\`$@!+*?]|[@!+*?](?!\())+")   # shell_scan: a plain run of word characters (a reserved word is one), up to an extended glob
EXTGLOB_OPEN = re.compile(r"[@!+*?]\(")                           # an extended glob pattern opens: @( !( +( *( ?(
RESERVED_LEADS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "time"}   # shell_scan: a command may follow these words when they stand in command position
UNREAD_LEADS = {"case": "a case statement", "coproc": "a coproc", "function": "a function definition",
                "select": "a select loop"}                               # shell_scan: a compound command whose parts the plain cut cannot place, refused in command position
GLUED_RESERVED = {"then", "do", "else", "elif", "fi", "done", "esac", "}", "if", "while", "until", "for", "select", "case", "function", "time", "coproc",
                  "in", "!", "{", "[["}   # shell_scan: every reserved word but ]], refused right after a ), }, ]], )), fi, done or esac with only blanks between
GLUE = re.compile(r"[ \t]*")                                                 # shell_scan: what may stand between a closing ) and such a word (blanks)
KEYWORD_OPEN = re.compile(r"(?:if|then|else|elif|fi|do|done|case|esac|while|until|for|select|function|time|coproc)[({]")   # shell_scan: a reserved word glued to ( or {
TIME_OPTION = re.compile(r"[ \t]+[\\'\"$]*-")                                # shell_scan: time followed by an option or --, quoted or not
EMPTY_PARENS = re.compile(r"\([ \t\n]*\)")                                    # shell_scan: the () of a function definition (an empty subshell is a syntax error)
FOR_READ = re.compile(r"[ \t]+(?:\(\(|[A-Za-z_][A-Za-z0-9_]*[ \t]*(?:[;\n]|[ \t\n]*in(?=[ \t\n;]|$)))")   # shell_scan: the for
                                                                          # loops the cut reads: for ((, for NAME in, for NAME; or for NAME and a newline
INTERPRETER_NAME = re.compile(r"(?:python|perl|ruby|php|lua|luajit|node|nodejs|deno|bun|tclsh|wish|Rscript|julia|fish|pwsh|guile|osascript)[0-9.]*")
INTERPRETER_CODE = {"python": "c", "perl": "eE", "ruby": "e", "php": "r", "lua": "e", "luajit": "e", "node": "ep", "nodejs": "ep", "fish": "c", "Rscript": "e",
                    "julia": "e", "pwsh": "c", "guile": "c", "osascript": "e", "tclsh": "", "wish": "", "deno": "", "bun": "e"}   # the letters whose value is the program
INTERPRETER_LONG_CODE = {"--eval", "--print", "--command", "--expression"}        # long options whose value is the program (node --eval, pwsh --command)


def heredoc_word(text, k):
    """(the delimiter of the heredoc whose word starts at text[k] with its quotes and backslashes taken off, the index past the word)."""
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
    """The line cut as the shell cuts it: (parts, texts), from shell_scan. parts as SEPARATOR.split gives them (a piece, the separator after it, the next piece
    ...), cut only at a ; | & && || or newline that no quote, backslash, substitution ($( ), <( ), >( ), a pair of backticks), ${..}, $[..] or arithmetic
    holds, and never in a comment; a heredoc body is left out (it is no word of the command, and the plain cut reads it), in a substitution too. texts: the
    text of every outermost substitution, wherever it stands (in a double-quoted string too), found past the quotes inside it, for the line to read it the
    same way on its own. The plain cut (pieces) splits a word at a quoted or escaped separator, so a word in front of the program could hide it
    (`env 'X=a;b' git push`, `git -c 'x.y=a;b' push`): this cut is a reading of its own (passes), and a command refused in any reading stays refused. Where
    the cut cannot be the shell's (shell_unread), the line is refused."""
    return shell_scan(text)[:2]


NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_")


def array_open(text, k):
    """True when the ( at text[k] opens the list of an array assignment: right after a word that is NAME= or NAME+= (NAME: [A-Za-z_][A-Za-z0-9_]*,
    from the start of the word), as `x=()`, `a+=( )`, `declare -a a=()`. Any other () is the one of a function definition (`f()`, `f+()`, `a-b=()`)."""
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
    """The shell construct of text that shell_scan does not model, said in a few words, or None: the line is refused for it (decide_call), wherever it stands."""
    return shell_scan(text)[2]


@functools.lru_cache(maxsize=256)
def shell_scan(text, depth=0, subst=False):
    """(parts, texts, why) of a command line read as bash reads it: parts and texts as shell_cut gives them, and why the first construct the scan does not
    model, or None. The guard does not model every construct of bash: it reads the ones its cut needs (quotes, $'..' and $"..", backslashes, $( ), <( ),
    >( ), backticks, ${..}, $[..], $(( )), (( )), comments, heredocs and here-strings, an extended glob @( ) !( ) +( ) *( ) ?( ) as one part of its word, a
    | in it too) and names the others, so that a line that holds one is refused instead of being read otherwise than bash reads it. This is a best-effort
    second layer that fails closed on the constructs below and claims nothing beyond them; the member sandbox, where the runtime has one, is the
    boundary. why names: a line
    continuation (a backslash right before a newline) outside quotes, ${..} and arithmetic, wherever it stands (bash joins the lines, so a word or a
    reserved word runs on across it: `ca\\<NL>se`); arithmetic, (( )) $(( )) or $[..], that holds << or >>; a case, a coproc, a select or the function keyword in command position, anywhere (its patterns and its
    NAME { } are no words the plain cut can place): after the start, a separator, a ( or a RESERVED_LEADS word or an assignment
    that itself stands in command position (where bash reads a reserved word as one: never the argument of a plain command, `echo time for bed`; [[ ]] is not
    read specially, so a ( or | in it opens command position as anywhere else and a pattern that holds a reserved word right after one is refused,
    `[[ $x =~ ^(if|for)$ ]]`: fail closed); a function
    definition (EMPTY_PARENS: an empty (), also right after @ + ! * ?, that does not follow NAME= or NAME+= at the start of a word, array_open); a for loop that is not `for ((`, `for NAME in`, `for NAME;` or `for NAME` and a newline
    (FOR_READ: `for NAME do` hides its body in the piece of the for); a reserved word or time glued to ( or { (KEYWORD_OPEN: `then(CMD)`, `if(CMD)`,
    `for((`); time with an option or -- in command position (TIME_OPTION: `time -p CMD`); any reserved word but ]] (GLUED_RESERVED: then,
    do, if, time, { ...) right after a ), }, ]], (( )), or a fi, done or esac in command position, that closes a compound command, glued to it (also to the
    )) of (( )), where no word starts for at_word) or with only blanks between (`if (true) then CMD`, `if ((1))then CMD`: the plain cut keeps the
    condition and CMD in one piece); a ! glued to a grouping in command position (`!(CMD)`, `!{`, `![[`); a # comment inside a substitution (subst: text is the text of a pair of backticks); a quote, a
    substitution, a ${..} or an arithmetic expansion still open at the end; a quote inside ${..} in a double-quoted string; an escaped < or > right before
    | or &; and a heredoc or here-string whose text an interpreter reads as its program, or a shell when the text holds what the plain cut reads otherwise
    than the shell (SHELL_CUT_HINT: a quote, a backslash, a comment, a substitution), directly or through a pipe (heredoc_program). The body of a heredoc
    is data: it is left out of the cut, and only the substitutions of a body whose delimiter is not quoted are read (as bash expands them). One pass over
    the text; the text of a pair of backticks is scanned on its own (depth: how deep, MAX_NESTED at most)."""
    if depth > MAX_NESTED:
        raise TooNested()
    n, texts, whys, level = len(text), [], [], [0]               # level: how many substitutions of this text are open (only the outermost text is kept)

    def fail(why):
        if not whys:
            whys.append(why)

    def tock(k):
        if not k % 4096:
            tick()

    def single(k):                                               # k past an opening ': the index past its closing one
        end = text.find("'", k)
        if end < 0:
            fail("a quote left open")
            return n
        return end + 1

    def ansi(k):                                                 # k past an opening $': the index past its closing ' (a backslash escapes the next character)
        while k < n and text[k] != "'":
            k += 2 if text[k] == "\\" else 1
        if k >= n:
            fail("a quote left open")
            return n
        return k + 1

    def dquoted(k, stop=None):                                   # k past an opening ": the index past its closing one; with stop, a heredoc body up to stop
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

    def backticks(k):                                            # k past an opening `: the index past its closing one; the text between is scanned on its own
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

    def arithmetic(k, close):                                    # k past $(( (( or $[: the index past the closing )) or ]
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

    def parameter(k, quoted):                                    # k past ${: the index past its closing }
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

    def dollar(k, quoted):                                       # text[k] is $: the index past what it starts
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

    def substitution(k):                                         # k past $( <( or >(: the index past its closing ), its text scanned as commands
        outer = not level[0]
        level[0] += 1
        end = commands(k, True)[0]
        level[0] -= 1
        if outer and text[end - 1:end] == ")" and not (end == n and whys):
            texts.append(text[k:end - 1])                        # (one left open is refused, and not read again)
        return end

    def bodies(k, pending, inside, plain):                       # k at the start of the line after a heredoc's line: the index past the bodies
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
                    stop, k = k, k + len(line) - len(bare) + len(word)   # $(cat <<E ... E): bash ends the body with the substitution
                    break
                k = end + 1 if end < n else n
            if stop is None:
                stop = k = n
            if SHELL_CUT_HINT.search(text, start, stop):
                plain[at] = False                                # a body the plain cut would read otherwise than a shell
            if not quoted:
                dquoted(start, stop)                             # a body whose delimiter is not quoted: its substitutions run
        return k

    def commands(k, inside):                                     # (the index past the commands from k, their parts); inside: in $( ) <( ) >( ), up to the ) that closes it
        parts, docs, pending = [], {}, []                        # docs: the pieces with a heredoc or here-string, and whether all of their texts are plain
        start, paren, at_word, lead = k, 0, True, True           # at_word: a word starts here; lead: a command may start here
        closer = (None, "")                                      # the index past the last ), }, ]] or (( )) that may close a compound command, and which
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
                    fail("a line continuation")                  # bash joins the lines: a word or a reserved word may run on across it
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
                    fail("a function definition")                # f+()(CMD), f@() { CMD; }: a name may end in @ + ! * ?, and an empty pattern is none
                end = extglob(k + 2)
                if end is not None:                              # @(a|b): one part of the word, its | no separator
                    at_word, lead, k = False, False, end
                    continue
            if c == "(" and at_word and text[k + 1:k + 2] == "(":
                at_word, lead, k = False, False, arithmetic(k + 2, "))")
                closer = (k, "))")
                continue
            if c == "(":
                if EMPTY_PARENS.match(text, k) and not array_open(text, k):
                    fail("a function definition")                # NAME () BODY; only NAME=() and NAME+=() are an empty array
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
                value = heredoc_word(text, j)[0]             # the text the here-string gives, its quotes taken off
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
                if sep == "\n" and pending:                      # the bodies of the heredocs of the line just ended: each up to its delimiter line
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
            glued = m.group(0) if m else ""                      # the word whatever at_word says: after (( )) a word glued to its )) is one bash reads
            if glued in GLUED_RESERVED and closer[0] is not None and GLUE.fullmatch(text, closer[0], k):
                fail("a %s right after a closing %s with no separator" % (glued, closer[1]))
            if word in ("}", "]]") or word in ("fi", "done", "esac") and lead:
                closer = (m.end(), word)
            if at_word:
                lead = lead and (word in RESERVED_LEADS or assignment(word))   # a reserved word opens command position only where it stands in one
            at_word = False
            k = m.end() if m else k + 1
        parts.append(text[start:])
        if inside:
            fail("a command substitution left open")
        heredoc_program(parts, docs)
        return n, parts

    def extglob(k):                                              # k past @( !( ... : the index past its ), or None when there is none on the line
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

    def heredoc_program(parts, docs):                            # a heredoc or here-string of a piece that a shell or an interpreter of its pipeline reads as its program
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
    """The program of a command (one piece of a cut) that reads its program from its standard input, or from the words xargs brings, or None: a shell
    with no -c string and no file (shell_source: sh, bash -s, sh - ...), and an interpreter (INTERPRETER_NAME) with no program option (python -c, perl -e,
    node -e ...) and no script file, or a program option with no value written after it behind xargs."""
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
    """(how, text): where an interpreter (INTERPRETER_NAME) PROG with the words after it takes its program from. ("code", TEXT): a program option's value
    (python -c TEXT, perl -e, node --eval=TEXT ...); ("open", None): a program option with no value written after it (the next word, one xargs brings, is
    the program); ("stdin", None): `-`, or `--` and nothing after it; ("script", WORD): a script file; ("none", None): no program option and no script (the
    program is the standard input, or the words xargs appends: -c CODE among them)."""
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
        return "script", t                                       # the script file: the input is its data
    return "none", None


def pieces(text, whole=False, top=True, cut=False):
    """The pieces of the line (the plain split on every separator, whatever the quotes), each with whether it is certainly run at the top level of the
    line, in order and unconditionally. The text of a piece is the cut that was always made: with the substitutions cut out (cut), or left whole
    (whole). top is False for a piece a cd in which may not change the directory of what follows: one that comes after || | or & (not after &&: see
    walk), or before a | or & (a pipeline and a background job run in a subshell), one inside ( ), a substitution, if/while/for/case, braces or a function, one after a quote that
    is still open, a here-document or a comment, or one cut off from the rest of its command by a substitution (`cd $(x)/y`). cut: the line is cut as the shell
    cuts it (shell_cut) instead, with the substitutions whole. frag is True for a piece that starts or ends inside a quote or next to an escaped separator
    (piece_end): the plain cut made it out of a word, and the shell never runs it as a command of its own (fragments)."""
    body, marks = (text, []) if whole or cut else subst_cut(text)
    parts = shell_cut(text)[0] if cut else (NOCLOBBER_SEPARATOR if ">|" in text else SEPARATOR).split(body)
    ends, pos = [], 0                                        # where each part ends, to find the separator a substitution's `;` is in
    for part in parts:
        pos += len(part)
        ends.append(pos)
    counted, j = {}, 1                                       # separator index -> [substitutions it starts, backticks it ends]
    for at, kind in marks:
        while ends[j] <= at:
            j += 2
        counted.setdefault(j, [0, 0])[0 if kind > 0 else 1] += 1
    out, depth, quote, heredoc, comment, piped = [], 0, "", False, False, False
    held = ("", False)                                       # what piece_end says of the piece before: the quote open after it, whether it ends in an escaped separator
    for k in range(0, len(parts), 2):
        tick()
        piece = parts[k]
        before, after = (parts[k - 1] if k else ""), (parts[k + 1] if k + 1 < len(parts) else "")
        piped = piped or before.strip() == "|"                # `a |& b` and `a |<newline> b` leave an empty piece between the | and the command
        opens, closes = counted.get(k - 1, (0, 0))
        ahead = counted.get(k + 1, (0, 0))[0]                # a substitution starts behind this piece: its command goes on after it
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
    """The texts that every cut of the command (passes) has only as fragments of a word (Piece.frag): `jq '.[] | {name,id}' f` is cut into `jq '.[]` and
    `{name,id}' f`, pieces the shell never runs as commands. A check that reads a word as the shell would expand it (brace_words) skips them: the cut as
    the shell cuts it has the whole command (shell_cut). A text that any cut has whole is no fragment."""
    frag, whole = set(), set()
    for _, ps in passes(command):
        for p in ps:
            (frag if p.frag else whole).add(p.text)
    return frozenset(frag - whole)


def find_commands(text):
    """The commands that find -exec, -execdir, -ok and -okdir run in a piece of a command line: what follows each of them, up to the next one."""
    return [c.strip() for c in re.split(r"(?:^|\s)-(?:exec|execdir|ok|okdir)(?=\s)", text)[1:] if c.strip()]


@functools.lru_cache(maxsize=64)
def passes(command):
    """The cuts of a Bash command line, read once per command (the checks of one call all ask): [(kind, pieces)], kind "main" for a cut of the whole line
    (every one starts in the directory the call does) and "inner" for the text of a substitution cut on its own (it runs wherever the line was). The line
    is cut at every ; && || | & and newline whatever the quotes, a comment or a heredoc body; a $( ), <( ), >( ) or backtick substitution is cut off as a
    command of its own, and the text inside each is also cut on its own; the cut with the substitutions left whole is read too (`git $(true) push`), and
    the cut with each substitution one word (subst_held: `X=$(echo a) rm ...` runs rm); a line
    continuation is read both ways, joined (the shell joins the lines) and as the newline it is in a comment. Last, the line cut as the shell cuts it
    (shell_passes), so that every command is judged at least once with the words bash gives it: a separator a quote or a backslash holds cuts no word there
    (`env 'X=a;b' git push`). A cut that is the same as one read already is not read again."""
    out = []
    for form in ((command.replace("\\\n", ""), command) if "\\\n" in command else (command,)):
        tick()
        out.append(("main", pieces(form)))
        if FIND_EXEC.search(form):                           # the command after -exec is a command of its own (find . -exec git X {} \;)
            extra = [c for p in out[-1][1] for c in find_commands(p.text)]
            if extra:
                out.append(("inner", pieces("\n".join(extra), top=False)))
        if SUBST.search(form):                               # and the line cut with its substitutions whole: a word a substitution builds stays in the command it belongs to
            out.append(("main", pieces(form, whole=True)))
        if HELD_START.search(form):                          # and with each substitution (a ${..}, $[..] or array with a blank) one word: `X=$(echo a) rm ...` runs rm, not `a)`
            for held in dict.fromkeys((subst_held(form), subst_held(form, True))):
                if held != form:
                    out.append(("main", pieces(held, whole=True)))
        for inner in substitutions(form):
            out.append(("inner", pieces(inner, top=False)))
        if SHELL_CUT_HINT.search(form):                      # the cut differs from the plain one only where a quote, a backslash, a substitution, a comment or a heredoc is
            out += [p for p in dict.fromkeys(shell_passes(form, "main", 0)) if p not in out]
    return tuple(out)


def shell_passes(text, kind, depth):
    """[(kind, pieces)] of text cut as the shell cuts it (shell_cut), the command after each find -exec in it (inner) and the text of each substitution in
    it (inner, each read the same way, MAX_NESTED deep at most)."""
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


SUBST_WORD = "`"                                            # what subst_held puts for a substitution: a lone backtick, which no environment and no assignment gives a value (a $NAME could be one), so a word it is in is one the guard cannot read (unresolved_at, UNREAD); one character, no longer than any substitution


HELD_START = re.compile(r"\$[({\[]|`|[<>]\(|=\(|\w\[")              # passes: a text subst_held may change
SUBSCRIPT_START = re.compile(r"(?:^|[\s;&|(`])[A-Za-z_]\w*\Z")      # subst_held: the name before the [ of a subscript assigned in a word (NAME[..]=)
ARRAY_START = re.compile(r"(?:^|[\s;&|(`])[A-Za-z_]\w*\+?=\Z")      # subst_held: the text before the ( of an array assigned in a word (NAME=(, NAME+=()
HELD_WORD = re.compile(r"[\s;&|()<>'\"`]")                     # subst_held: what makes a ${..}, $[..] or array word more than one word for the plain split
WORD_CHAR = re.compile(r"\w")                                # name_before: a character of the word a name is


def name_before(pattern, text, i, end):
    """pattern.search(text, max(0, i - 256), i), SUBSCRIPT_START or ARRAY_START: a name after a separator or at the start of the text, and what follows it up
    to i, the bracket. end: where the name ends (i, or before the += or = of an array). No separator is a word character, so a match starts right before
    the word that ends at end, and the search starts there instead of at each of the 256 places before i (a search per bracket cost a line of brackets
    seconds). Every bracket asked about reads the budget."""
    tick()
    lo, s = max(0, i - 256), end
    while s > lo and WORD_CHAR.match(text, s - 1):
        s -= 1
    return pattern.search(text, max(lo, s - 1), i)


def subst_close(text, j, quoted, pair="()", known=None, depth=0):
    """The index of the ) that closes the substitution whose ( is at j, or len(text); pair: the brackets counted, () or the {} of ${..} and the [] of $[..].
    quoted: a quoted string inside it is skipped (a bracket in it is text; a $( in a double-quoted one is followed in); else every bracket counts, as
    substitutions() reads them. known: a dict of the closer (or len(text)) of every opening bracket a scan with the same text, quoted and pair passed. The scan
    from a bracket is the same whichever scan reached it, so a bracket in known is skipped with its block, or its answer given, and the text is not read
    again: subst_held asks at every [ of a line, and a line of subscripts that are never closed was read to its end once per [ (the square of its length).
    depth: the substitutions in double-quoted strings this scan is inside; past MAX_NESTED the command is refused (TooNested), before the stack runs out."""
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
            if known[j] >= n:                                # never closed: no bracket before it is either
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
    """text with each outermost $( ), <( ), >( ) and backtick substitution replaced by SUBST_WORD, one word with no blank or separator in it. The other cuts
    split a substitution with a blank or a separator in it into words and pieces, so the program after an assignment from one (`X=$(echo a) rm -rf DIR`,
    `env X=$(a; b) PROGRAM`) was read as `a)` or `b)`; here it is the program, judged as any command, and the substitution's own text is read on its own
    (substitutions). A ${..}, a $[..] and the ( ) of an array assigned in a word (NAME=(..), NAME+=(..)) are one word for bash too, and one with a blank,
    a separator, a bracket or a quote in it is held the same way (`X=${Y:-a b} rm`, `X=$[1 + 2] VERB`, `X=(a b) VERB`), and so is the subscript of an
    assignment word (`a[1 + 1]=x VERB`: bash reads it as one word, says it is no valid name, and runs VERB). quoted: the quoted strings inside
    them are read as the shell reads them (`$(echo "(")`); passes() reads both ways. One that is never closed is left as it is from its start."""
    out, i, n, closers = [], 0, len(text), {}                # closers: what the scans of the subscripts found (subst_close known)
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
        if c == "[" and name_before(SUBSCRIPT_START, text, i, i):          # NAME[1 + 1]=x: bash reads the subscript with its blanks as one assignment word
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
    """The commands of a Bash command line as texts, in the order of passes() (the plain, conservative split: a verb in quoted text is found too). Read once per
    command (the checks of one call all ask)."""
    return tuple(p.text for _, ps in passes(command) for p in ps)


INERT = {"echo", "cat", "tee", "grep", "egrep", "fgrep"}   # programs that do nothing with the text of an argument or of their input but print, write or search it (not printf: -v assigns)
INERT_GIT = {"commit", "log", "status", "diff", "show", "add"}       # git subcommands that are in the same case (git commit -m TEXT, git commit -F -)
MASK_BAIL = re.compile(r"[\\`\0\r\x0b\x0c]|\$[\[\x27\"({]|[<>]\(")  # a backslash, a substitution, $'..', $"..", ${..}, $[..], a control character: not read here
MASK_BAIL_STRICT = re.compile(r"[`\0\r\x0b\x0c]|\$[\[\x27\"({]|[<>]\(")   # the same without the backslash: strict reading finds the ones that stand outside a quoted string (a backslash in a word) and those that end one itself
ESCAPED_IN_QUOTES = re.compile(r"\\[\\\"$`\n]")                 # in a double-quoted string a backslash escapes only these (and the closing quote), so any other is a plain character
FILTERS = {"head", "tail", "wc", "true", "false"}            # commands that only cut, count or answer what they are given: in a line of inert commands they do not make the quoted text a command (they write no file and run nothing)
HELD = "\x02"                                                # stands in mask_data for a commit message that a quoted heredoc holds (held_messages)
MESSAGE_OPEN = re.compile(r"\"\$\([ \t\n]*cat[ \t]+<<(-?)[ \t]*(?:'([A-Za-z_][A-Za-z0-9_]*)'|\"([A-Za-z_][A-Za-z0-9_]*)\"|\\([A-Za-z_][A-Za-z0-9_]*))[ \t]*\n")
MESSAGE_CLOSE = re.compile(r"[ \t\n]*\)\"")                 # the blanks of the shell: \s would take a no-break space, which is part of a word
MASK_TOKEN = re.compile(r"""'|"|<<<|<<-?|[;|&\n()]|[ \t]+|#|[^'"<;|&\n()# \t]+|.""", re.S)
HEREDOC_WORD = re.compile(r"""[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|([^\s;&|<>()'"]+))(?=[ \t\n;&|)<>]|$)""")
MASK_SEPARATORS = re.compile(r"[;|&\n]")
REDIRECT_END = re.compile(r"[<>][|&]?$")                    # a word that is a redirection whose file is the next word (>, &>, 2>>, {fd}>, >|, >&)
HARMLESS = {"chmod", "mkdir", "ls", "touch", "mv", "cp", "rm", "rmdir", "ln", "pwd", "cd", "true", "false", ":", "test", "[", "wc", "head", "tail", "stat", "date", "sleep",
            "basename", "dirname", "realpath", "readlink", "mktemp", "du", "file", "diff", "cmp"}   # commands that run no file and no program they are given (not sort, sed, awk, find, make, env, a shell, an alias ...)
EXPANDED_LINE = re.compile(r"\$[({\[]|`|\\")               # in the body of a heredoc whose delimiter is not quoted: what the outer shell expands (it runs a substitution) or joins to the next line
BODY_CUT = re.compile(r"\$\(|[;&|()`\n]")
BODY_WORDS = re.compile(r"[\s,{}]+")                         # a brace word ({qargi,x}) is read as its alternatives
ANSI_QUOTED = re.compile(r"\$['\"]")                         # $'..' and $".." spell words the plain split reads as the string they stand for (ansi_c)
PROSE_WORD = re.compile(r"^[A-Za-z]+[,.:;!?]?$")
BODY_NAMES = frozenset(SCRIPTS) | {"project"}               # a line of a body that starts a command with one of these names is a lead-only verb the receiver could run later
BODY_MARKS = ("QARGI_LEAD", "QARGI_INSTANCE", "QARGI_NESTED", MEMBER_MARK) + KEY_PREFIXES   # and so is a line that sets one of the lead's variables or names the signing key
BODY_LEADS = WRAP | SHELLS | {"eval", "source", ".", "if", "then", "do", "else", "elif", "while", "until", "!", "python", "python3", "perl", "ruby", "node", "make", "doas", "coproc"}   # words that put a command after them


def inert_command(words):
    """True when the command whose words are given does nothing with the text of its arguments or its input (see mask_data)."""
    return bool(words) and (words[0] in INERT or (words[0] == "git" and len(words) > 1 and words[1] in INERT_GIT))   # a quoted word carries \x01: it is no name here


def runs_something(words):
    """True when a command (given as its words) could run the file that a heredoc wrote in the same line, or change what a later command name stands for (an
    assignment alone, alias, export, eval ...): any command but those of HARMLESS, which look at files, make them, move them or remove them and run nothing."""
    return bool(words) and words[0] not in HARMLESS


def starts_lead_verb(line):
    """True when a line of a heredoc body starts a command that the guard refuses, or sets a variable it protects: a command with the name of qargi or of one of its
    scripts (also behind sudo, env, a shell, a keyword, a redirection, a brace word: `then qargi upgrade`, `bash -c qargi upgrade`, `{qargi,x} upgrade`), the word
    project, QARGI_LEAD, QARGI_INSTANCE, QARGI_NESTED, QARGI_MEMBER_RUN, marshal_ (the signing key), and a $'..' or $".." that could spell any of them. A name in the middle of a
    sentence (`the project set of answers`) is no command."""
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
    """The lines of a heredoc body that the plain split must still read: those that start a lead-only verb (starts_lead_verb) and, when the delimiter is not
    quoted and the outer shell expands the body, those with an expansion or a backslash. A line continuation joins the lines first, as the plain split reads it."""
    lines = body.replace("\\\n", "").split("\n")[:-1]
    tick()
    return "".join(ln + "\n" for ln in lines if (not quoted and EXPANDED_LINE.search(ln)) or starts_lead_verb(ln))


def mask_data(command):
    """The command with its data made harmless to the plain split, or the command itself. The split (segments) cuts a line at every ; | & and newline,
    inside quotes and heredocs too, so `git commit -m "Docs; qargi packs seed"` and a heredoc that a commit message is written from were refused as the
    verb they mention. When EVERY command of the line is one that only prints, writes or searches (INERT: echo, cat, tee, grep, egrep, fgrep; git commit|log|status|
    diff|show|add; not printf, whose -v NAME assigns a variable, and an array subscript in NAME runs a substitution), a quoted string of it cannot run
    anything, and a heredoc body is the input of such a command: the separators in the quoted strings become blanks and the heredoc bodies are cut out
    (the delimiter line stays), and nothing else changes, so a redirection or a path in the line is still judged. Any other command in the line (a shell,
    make, find, a script, a function, an assignment, a keyword, a group), a comment, a backslash outside a quoted string or one that escapes in a double-quoted
    one (before a quote, a backslash, a $, a backtick or a newline: it may end the string where the shell does not), a substitution, $'..', ${..}, a quote or heredoc that
    is never closed, a heredoc delimiter that starts with # (bash reads it as a comment): the command is returned as it is, and the plain split reads all of it. head, tail, wc,
    true and false (FILTERS) may stand beside the inert commands (`grep -n "a;b" f | head`, `grep x f || true`): they cut, count or answer and run nothing from the text. A commit message held by a
    quoted heredoc, `git commit -m "$(cat <<'EOF' ... EOF)"`, is read as the word it is (held_messages gives the line with HELD for each, mask_scan asks that every one is the whole word after the
    -m of a git commit and outside any quote), and the result has `"-"` in its place. A quoted string that names a file is not blanked: one in a
    word that holds a < or > (`>"a;b"`, `&>"a;b"`, `&>>"a;b"`, `x>"a;b"`, `{fd}>"a;b"`) or in the word after one (`> "a;b"`), and the command is returned
    as it is when a quoted string with a separator is among the words of tee (the files it writes). A line with another command in it still has its heredoc
    bodies cut out, when the command that receives the body is one of those (and does not pipe it on: `cat <<E | sh` runs it) and every other command of the
    line only looks at files, makes them, moves them or removes them (HARMLESS: chmod, mkdir, ls ...; not a shell, make, a script, an alias, an export, an
    assignment alone: runs_something), so that the file cannot be run in the line: a script a member writes with a heredoc and then makes executable is not read as
    the commands its text mentions. The lines of such a body that start a lead-only verb stay (readable_lines), so a file
    written with `qargi upgrade` in it is refused as before; a body whose delimiter is not quoted keeps the lines the outer shell expands. Used for the verbs
    that change a skill or the marshal, not for push/gh/ssh (blocked() reads the whole text); separator_path_refusal() judges such a name as a path."""
    held = held_messages(command)
    if held:                                                 # a commit message held by a quoted heredoc is data too: read the line with a stand-in for each
        out = mask_scan(held, True, True)
        if out is not None:
            return out.replace(HELD, '"-"')
    out = mask_scan(command, True)
    return out if out != command or "<<" not in command else mask_scan(command, False)


def held_messages(command):
    """The command with each `"$(cat <<'DELIM' ... DELIM)"` (a quoted heredoc that cat prints, inside a double-quoted string) replaced by HELD, or None when it has
    none. This is the shape `git commit -m "$(cat <<'EOF' ... EOF)"` writes a message in: the body is literal (the delimiter is quoted, so the shell expands nothing in it),
    and cat prints it into the string, so it is the text of the message and no command. Only the shape is cut out here; that the stand-in is the value of the -m of a
    git commit, and that every other command of the line is one that runs nothing from its text, is asked by mask_scan (held), which gives the line back unread otherwise."""
    if HELD in command or "<<" not in command:
        return None
    out, pos, found = [], 0, False
    while True:
        tick()
        m = MESSAGE_OPEN.search(command, pos)
        if not m:
            break
        delim, s = next(g for g in m.groups()[1:] if g is not None), m.end()
        while True:                                         # the first line that is the delimiter ends the body, as the shell reads it (<<- strips the tabs in front of it)
            nl = command.find("\n", s)
            line = command[s:len(command) if nl < 0 else nl]
            if (line.lstrip("\t") if m.group(1) else line) == delim:
                break
            if nl < 0:
                return None                                   # the delimiter never comes
            s = nl + 1
        close = MESSAGE_CLOSE.match(command, s + len(line) + 1 if nl >= 0 else len(command))
        if nl < 0 or not close:
            return None                                       # something else than the end of the substitution follows the body
        out += [command[pos:m.start()], HELD]
        pos, found = close.end(), True
    return "".join(out) + command[pos:] if found else None


COMMIT_FLAGS = frozenset({"--all", "--signoff", "--no-verify", "--no-edit", "--amend", "--edit", "--quiet", "--verbose", "--allow-empty", "--allow-empty-message",
                          "--no-status", "--include", "--only", "--reset-author"})     # the options of git commit that take no argument (the long ones; the short ones are COMMIT_SHORT)
COMMIT_SHORT = "asnevqio"                                     # the short ones: -a -s -n -e -v -q -i -o, alone or in a cluster that may end in m


def message_words(ws, at):
    """True when the words at the indices at of the git commit ws are, each, the argument of a message option of it: -m, --message, or a cluster of the short options
    of COMMIT_SHORT that ends in m (-am). The words are read from the first one on through options whose arity is known (COMMIT_FLAGS, COMMIT_SHORT, the message options) and
    the words that are no option, every one before the stand-in a plain literal (no $, backtick, glob, brace, ~, redirection: the shell could make of it no word, or more than one); an option the guard does not know may take the next word (--author -m), and a word that was quoted may be an option as git sees it ('--', "-a"), so the line is given back unread; a quoted message is the argument of -m and is no such word; nothing past -- counts."""
    if any(re.search(r"[$`*?\[{}~<>\x03]", w) for w in ws[2:max(at)]):
        return False                                         # a word that the shell expands or a redirection before the stand-in: the words git gets are not these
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
            return False                                     # an option the guard does not know, or a word that was quoted (mask_scan keeps only that it was): '--' ends the options for git, "-a" is an option
        else:
            k += 1
    return taken == set(at) and all(ws[j] == HELD for j in at)


TEXT_BAIL = re.compile(r"[\0\r\x0b\x0c]")                    # mask_text: a control character, read nowhere as text
TEXT_EXPANDS = re.compile(r"`|\$[\[({]")                    # mask_text: a substitution, ${..} or $[..] in an unquoted word, a double-quoted string or an unquoted heredoc body
TEXT_CUT = re.compile(r"[;|&\n`()]")                         # mask_text: what the plain split cuts a line at, blanked in a quoted string that is data
TEXT_PLACES = ("cd", "pushd", "popd")                        # they change the directory and run nothing


def printf_data(ws):
    """True when the command with the words ws (mask_scan's, a quoted string that starts with - marked \\x01-) is printf with a format that is no option and no
    expansion: printf -v NAME assigns, and a subscript in NAME runs a substitution. The shell takes the redirections out before printf reads its words
    (`printf 2>/dev/null -v r ...` assigns), so they are read out first, and the first word left is the format: it must be a plain word or string that does
    not start with - and expands nothing: no $, no unquoted glob, brace or tilde (`?v` matches a file named -v, `{-v,x}` is -v x). A word that starts with -v
    (or a quoted one that starts with -) anywhere after it refuses the reading too."""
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
    if not args or re.search(r"[$\x03<>*?\[\]{}~]", args[0]) or args[0].replace("\x01", "").startswith("-") or args[0] == "":     # a quoted part is \x01: what is left is unquoted
        return False
    return not any(a.replace("\x01", "").startswith("-v") or a.startswith("\x01-") for a in args)


def text_command(ws):
    """True when the command with the words ws runs nothing of the text it is given and writes nowhere but where its words say (mask_text): echo, cat,
    tee, grep, egrep, fgrep (INERT; tee's files and every redirection are judged by the plain reading), a filter (FILTERS: head, tail, wc, true, false),
    cd, pushd, popd (TEXT_PLACES), printf with a format (printf_data).
    git is none: it writes the repository it finds above the directory (~/.git too) and runs its hooks, places the guard does not judge from its words.
    No interpreter is one either: python, perl or node can start a process or write a file from their text in more ways than a list of names can hold (an
    alias of os.system, getattr, posix_spawn, a line continuation, open(..., "w"))."""
    return bool(ws) and (ws[0] in INERT or ws[0] in FILTERS or ws[0] in TEXT_PLACES or printf_data(ws))


def mask_text(command):
    """The command with the text no shell runs made harmless to the plain split, or the command itself: the second reading of a line refused for a lead verb
    (skill_refusal), for that verb only. Every command of the line must be one text_command allows; a comment, a backslash outside a quoted string or one that
    escapes in a double-quoted one, $'..' or $"..", a substitution, ${..} or $[..] outside a single-quoted string (in a word, a double-quoted string or an unquoted
    heredoc body: the shell runs or expands it), a quote or heredoc never closed and a control character give the command back as it is. A single-quoted
    string is data whole, its backticks and $( too; the ; | & newline ( ) and backticks of the quoted strings become blanks, and the heredoc bodies are cut
    out."""
    return mask_scan(command, True, text=True)


def mask_scan(command, strict, held=False, text=False):
    """mask_data's reading of the command, strict (every command of the line is inert, so quotes and every body are data) or not (only the bodies that an inert
    command receives are cut, and only their lines that cannot be a lead-only verb). held: the command has HELD in it for each commit message that a quoted heredoc
    holds (held_messages): each must be the whole word after the -m of a git commit, outside any quote, and the answer is None, not the command, for a line that is
    read as it is. text: mask_text's reading (strict too)."""
    fail = None if held else command
    if strict and "<<" in command and "\\" in command:
        return fail                                         # bash takes the delimiter of <<\D as D, and the scan below as \D: where the body ends would differ, and lines in between be cut out unread
    if text:
        if TEXT_BAIL.search(command) or not QUOTED.search(command):
            return command
    elif strict and (MASK_BAIL_STRICT.search(command) or not (held or QUOTED.search(command))):
        return fail if MASK_BAIL_STRICT.search(command) else command
    n, pos, count = len(command), 0, 0
    words, cur, spans, pending, docs = [], [], [], [], []      # docs: the heredocs of the command being read, pending: those of the line, waiting for its newline
    redir = False                                               # the word being read holds a < or >
    quotes = []                                                 # (start, end) of the quoted strings that hold a separator (for text, a substitution too)
    stood = 0                                                   # the stand-ins found as the message of a git commit

    def runs(ws):
        """True when the command with the words ws could run something from the text of the line."""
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
                return fail                                 # never closed
            if strict and t == '"' and ESCAPED_IN_QUOTES.search(command, end, j + 1):
                return fail                                 # a backslash that escapes in a double-quoted string (it may escape the quote that was taken for its end)
            if text and ((t == '"' and TEXT_EXPANDS.search(command, end, j)) or command[pos - 1:pos] == "$"):
                return fail                                 # a substitution the shell runs in a double-quoted string, or $'..' and $"..", which spell other text
            target = redir or (not cur and bool(words) and bool(REDIRECT_END.search(words[-1])))   # a file a redirection names
            if (TEXT_CUT if text else MASK_SEPARATORS).search(command, end, j):
                if words and words[0] == "tee":
                    return fail                             # a file tee writes: the plain split reads it, and separator_path_refusal the name
                if strict and not target:
                    quotes.append((end, j))
            cur.append(("\x01\x03" if t == '"' and re.search(r"[$`]", command[end:j]) else "\x01") + ("-" if text and command[end:end + 1] == "-" else ""))     # \x03: a double-quoted string that the shell expands ($VAR, $@); for text, - after \x01: one that starts with -
            end = j + 1
        elif t == "<<<":
            end_word()
            words.append(t)
        elif t in ("<<", "<<-"):
            end_word()
            if held:
                words.append(t)                             # a redirection is no argument of git: message_words must see it, as it sees < and >
            m = HEREDOC_WORD.match(command, end)
            if not m or (m.group(3) or "").startswith("#"):
                return fail                                 # no delimiter, or one bash reads as a comment (`cat <<#E`)
            docs.append((next(g for g in m.groups() if g is not None), t == "<<-", m.group(3) is None))
            end = m.end()
        elif t == "(" or t == ")":
            return fail
        elif t == "#":
            if not cur:
                return fail                                 # a comment
            cur.append(t)
        elif t == "&" and (command[pos - 1:pos] in ("<", ">") or command[end:end + 1] == ">"):
            cur.append(t)                                   # 2>&1, <&3, &>file: a redirection, not a separator
        elif t == "|" and command[pos - 1:pos] == ">":
            cur.append(t)                                   # >| file
        elif t in (";", "|", "&", "\n"):
            end_word()
            inert = inert_command(words)
            if runs(words):
                return fail
            pending += [d + (inert and t != "|",) for d in docs]     # the receiver of a body: a command that only prints or writes, and does not pipe it on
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
                            return fail                     # the delimiter never comes
                        s = nl + 1
                        count += 1
                        if not count & 255:
                            tick()
                    if text and not quoted and EXPANDED_LINE.search(command, body, s):
                        return fail                         # a body the shell expands: a substitution in it runs
                    spans.append((body, s, quoted, receiver))
                    s = n if nl < 0 else nl + 1
                pending = []
                end = s
        elif t[0] in " \t":                                       # a run of blanks is one token: it ends the word as a single one does
            end_word()
        else:
            if strict and "\\" in t:
                return fail                                 # a backslash outside a quoted string escapes the next character, a quote or a separator too
            if text and TEXT_EXPANDS.search(t):
                return fail                                 # a substitution, ${..} or $[..] in a word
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


UNKNOWN_DIR = "\0unknown"                                   # in the directories the shell may be in: a directory the guard cannot name (`cd $(dirname $PWD)`, `cd "$d"`, `env -C $d`)
MAX_DIRS = 24                                                # directories the shell may be in at once, at most: a cd that may or may not happen doubles them
CD_FLAGS = ("-P", "-L", "-e", "-@", "--")
PLAIN_CD = re.compile(r"\s*(?:cd|pushd|popd)(?:\s|$)")


class TooManyDirs(TooSlow):
    """A command line that changes directory in more than MAX_DIRS ways that cannot be told apart (each cd that may not happen doubles the places the next
    command may run in): the call is refused, not judged from some of them."""


class Assigned(dict):
    """The plain assignments of one command line: name -> the values the line gives it (in any order: a name assigned twice has both). It is an argument of the
    cached checks, so it is hashed by identity; line_assignments() returns the same object for the same text. loops: the names that only a `for` sets (the
    walk of directories does not follow them: a cd in a loop runs again from the directory the last turn left). names: every name the line assigns, also
    one it leaves out of the table (a value it cannot read), whose value in the environment is then no value it has. sourced: the line sources a file (`.`,
    `source`), which may set any name, so no name has the environment's value or the table's (unknown, see unknown_name). reads: for the read of the
    signing key (key_named), every value the line gives a name in plain words, also one that the line makes unknown for a write and a cd (read X after X=DIR,
    X=$(cmd) after X=DIR): the line's order is not followed, so a read before the one that makes it unknown takes such a value.
    unknown: the names of a joined line (join_assignments) that keep the values one line gives them in the table and are unknown all the same, since the
    other line makes them so: a write through one is judged both ways (unresolved_root)."""
    __hash__ = object.__hash__
    loops = frozenset()
    names = frozenset()
    sourced = False
    reads = types.MappingProxyType({})
    unknown = frozenset()


def unknown_name(m, assigned):
    """True when the name of m, a match of VARIABLE, has a value on the line that the guard cannot read: the line sources a file, or it assigns the name
    a value it does not know (Assigned.names, out of the table: read X, d=$(cmd); or Assigned.unknown, a joined line)."""
    if assigned is None:
        return False
    name = m.group(1) or m.group(2)
    return getattr(assigned, "sourced", False) or (name in getattr(assigned, "names", ()) and name not in assigned) or name in getattr(assigned, "unknown", ())


ASSIGN_WORD = re.compile(r"([A-Za-z_]\w*)(\+?)=(.*)\Z", re.S)
VARIABLE = re.compile(r"\$(?:\{(\w+)[^{}]*\}|(\w+))")
ASSIGN_BUILTINS = ("export", "declare", "typeset", "local", "readonly")
NAME_WORD = re.compile(r"[A-Za-z_]\w*\Z")


def set_unread(toks, i):
    """The names the command at toks[i] gives a value the guard cannot read, from its input or by name: every name among the words of read (REPLY with
    none), mapfile and readarray (and MAPFILE), getopts (and OPTARG, OPTIND), the name of select and of a for with no `in` (the arguments), the name after
    printf -v, and every name a declare, typeset, local, export or readonly with -n makes a reference to another. A word that is the value of an option
    (a delimiter, a prompt) is taken for a name when it reads as one: the guard then refuses a little more."""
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
MAX_VALUES = 32                                              # the values the line gives one name, at most (a name it gives more is unknown from then on, as a variable the guard cannot read is)
MAX_VALUE_LEN = 16384                                        # the length of a value built from other variables, at most (no path is longer than 4096): a chain of assignments that builds on the one before then costs a bounded text at each step, so the whole line costs time in proportion to its length


def with_assigned(word, assigned, skip=()):
    """The words word stands for when every $NAME and ${NAME...} the line assigns is replaced by each value it gives (a ~ at the start of a value is the home directory,
    as at the assignment); [word] when it names none. The names the line does not assign stay as written, for expand_path and the callers."""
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
    """The variables a command line sets in plain words, for the checks that read a name through a variable: NAME=VALUE in front of a command or after export, declare,
    typeset, local and readonly, NAME+=VALUE, and the variable of `for NAME in WORDS`. A value that holds a substitution or is an array is left out (the name stays
    unresolved, and key_named refuses a path it is placed in), and so is a name the line sets from input or by name (set_unread: read, mapfile, printf -v,
    declare -n ...), which stays in names and out of the table; every value the line gives a name in plain words stays in reads all the same, for the read of
    the key (Assigned.reads). The order is not followed: a name used before the line assigns it still stands for the value, which
    refuses a little more and misses nothing.
    The values are resolved once, in the order of the line: the table holds, for each name, the values it stands for with the names in them already replaced, so a chain
    (`x2=$x1/b; x3=$x2/b ...`) costs one step per assignment and not one per link behind it. A name has at most MAX_VALUES values (a name the line gives more, a loop over
    more than that many words or the same name set many times, is dropped from the table: it is unresolved from then on, as a name with a substitution is) and a value built from
    other names is at most MAX_VALUE_LEN long (a literal text is any length); a line that goes past the length is refused (TooManyValues) and not cut. A name an earlier line of the chain has not
    set when its value is read stays as written (`a=$b/x; b=DIR`), which key_named does not resolve: it refuses it before a name that starts with marshal_."""
    table, looped, plain, opaque = Assigned(), set(), set(), set()
    reads, crowded = {}, set()                                # Assigned.reads, and the names given more than MAX_VALUES values there

    def values(tab, name, plus, value):
        vals = with_assigned(value, tab)
        cur = tab.get(name, ())
        if plus and cur:
            vals = [c + v for c in cur for v in vals]         # an append goes on from the values the line gave, and the earlier values stay too, so the count still doubles at each append (2, 4, 8, 16, 32 after 1 to 5; the sixth passes the cap and the name is unknown)
        if "$" in value and any(len(v) > MAX_VALUE_LEN for v in vals):      # a literal text is any length; a value built from others grows with each step of a chain
            raise TooManyValues()
        return tuple(dict.fromkeys(cur + tuple(vals)))

    def add(name, plus, value, loop=False):
        (looped if loop else plain).add(name)
        substituted = value.startswith("(") or "$(" in value or "`" in value or "<(" in value or ">(" in value
        if not substituted and name not in crowded:           # for the read of the key: every value in plain words, whatever makes the name unknown for a write
            got = values(reads, name, plus, value)
            if len(got) > MAX_VALUES:
                crowded.add(name)
                reads.pop(name, None)
            else:
                reads[name] = got
        if name in opaque:
            return                                            # a name that is unresolved stays so (its other values are not taken for it)
        if substituted:
            opaque.add(name)                                  # the cut of the line without its substitutions reads `d=$(cmd)` as `d=`: a value the guard cannot know, not an empty one
            table.pop(name, None)
            return
        merged = values(table, name, plus, value)
        if len(merged) > MAX_VALUES:                          # past the cap the name is unknown from then on, as a variable the guard cannot read is (a loop over many words, a name set many times)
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
                table.sourced = True                          # . FILE, source FILE: the file may set any name
            for name in set_unread(toks, i):                  # read X, mapfile X, printf -v X, for X (no in), declare -n X=Y: a value from input or by name
                plain.add(name)
                opaque.add(name)
                table.pop(name, None)                         # unknown for a write and a cd; its values stay in reads for the key
    for name in opaque:                                       # a name any assignment gives a value it cannot read stays unresolved (d=src; d=$(cmd); cat $d/marshal_x)
        table.pop(name, None)
    table.loops = frozenset(looped - plain)
    table.names = frozenset(looped | plain)
    table.reads = types.MappingProxyType(reads)
    return table


def join_assignments(outer, inner):
    """The assignments of an outer line and of the text it hands to eval or a shell (which sees them when they are exported, and the guard does not tell). A name
    either line makes unknown (unknown_name: read X, d=$(cmd)) is unknown in both (Assigned.unknown), and the values the other gives it stay in the table
    for a write and a cd, and in reads for the key."""
    if not outer and not getattr(outer, "names", None) and not getattr(outer, "sourced", False):
        return inner
    if not inner and not getattr(inner, "names", None) and not getattr(inner, "sourced", False):
        return outer
    both, many, reads, crowded, unknown = Assigned(), set(), {}, set(), set()
    for t in (outer, inner):
        for k, v in t.items():
            both[k] = tuple(dict.fromkeys(both.get(k, ()) + v))
            if len(both[k]) > MAX_VALUES:
                many.add(k)                                   # more values than the cap: the name is unknown, as in line_assignments
        unknown |= {k for k in getattr(t, "names", ()) if k not in t} | getattr(t, "unknown", frozenset())     # unknown on either line, whatever the other gives it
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
    both.unknown = frozenset(k for k in unknown if k in both)     # one with no value left is unknown by names already
    return both


def moved(dirs, args, certain, visited, cdpath=False, assigned=None):
    """The directories the shell may be in after `cd ARGS` from any of dirs. certain: the cd is a plain command of the top level, so it changes the
    directory when the directory is there (a directory that is not there yet may be made by a command before it: both are kept). Anything else keeps
    the directory it was in as well. `cd -` is any directory the line has been in. assigned: the variables the line sets (a `cd $d` goes to each value, and the directory stays unknown too: bash may give the name another value or split it).
    A target with an expansion with an operator (operated: `cd DIR/${X#foo}`, `env -C DIR/${X%x}`) leaves the directory unknown too, whatever the line or the environment gives X."""
    ops = [t for t in args if t not in CD_FLAGS]
    if ops == ["-"]:
        return list(dict.fromkeys(dirs + visited))
    target = ops[0] if ops else "~"
    targets = with_assigned(target, assigned, assigned.loops if assigned else ())
    unknown = (any(UNKNOWN.search(expand_path(t)) for t in targets) or cdpath or targets != [target]      # a value the line gave is a guess (read, printf -v, declare -n, select or word splitting can change it), so the unknown directory stays
               or any(operated(m) for m in VARIABLE.finditer(target))                    # ${X#foo}, ${X%x}: not the value of X, whatever the environment gives it
               or any(unknown_name(m, assigned) for m in VARIABLE.finditer(target)))     # read X, d=$(cmd), . FILE: a value the line gives it that the guard cannot read, not the environment's
    certain = certain and len(ops) <= 1 and not target.startswith("-") and not unknown and len(targets) == 1
    new = [UNKNOWN_DIR] if unknown else []                    # the shell is in a directory the guard cannot name: relative writes are refused there (unknown_dir_refusal)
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
    """The directory `env -C DIR` or `env --chdir=DIR` among the words before the program (toks[:i]) names, else None: the program runs there."""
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
    """Every piece of every cut of the command, with the directories the shell may be in when it runs it: (n, ps, text, dirs). ps: the pieces of the
    cut and n the place of this one in it. here: the directory the call runs in (or a list of them). A plain `cd` at the top level of the line changes
    them for what follows (after an && only if the commands before it in the chain are plain cds too: `pushd d && popd && cmd`); a cd anywhere else (a
    subshell, a substitution, an if, after || or `cmd &&`, before a pipe, with an option or two directories ...)
    leaves the directory it was in among them, and every command is judged from each. pushd and popd are followed like cd. Each cut starts in the
    directory of the call, and a substitution's own text in any directory the line has been in, so a cd is never applied twice to one command. A cd to a word
    that holds a variable the line assigns (assigned, else line_assignments) goes to each value."""
    start = list(dict.fromkeys([here] if isinstance(here, str) else here))
    visited = list(start)
    assigned = line_assignments(command) if assigned is None else assigned
    cdpath = "CDPATH" in command or bool(os.environ.get("CDPATH"))      # a CDPATH can send any cd to another directory than the one it names
    for kind, ps in passes(command):
        dirs = list(start) if kind == "main" else list(visited)
        if len(dirs) > MAX_DIRS:
            raise TooManyDirs()
        stack, ran = [], False                               # ran: the piece before was a cd that is certain
        for n, piece in enumerate(ps):
            tick()
            toks, i = parsed(piece.text)
            chdir = env_chdir(toks, i)
            yield n, ps, piece.text, (moved(dirs, [chdir], False, visited, cdpath, assigned) if chdir else dirs)     # env -C DIR PROGRAM runs PROGRAM in DIR, once
            prog = os.path.basename(toks[i]) if i < len(toks) else ""
            if prog not in ("cd", "pushd", "popd"):
                ran = False
                continue
            certain, rest = piece.top and bool(PLAIN_CD.match(piece.text)) and (ran or not piece.chained), toks[i + 1:]    # after &&, only when everything before it in the chain is such a cd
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


@functools.cache                                     # the files do not change while one command is judged
def run_like(p):
    """True when the directory p holds the record `qargi local prepare` makes: ability and refs.before, or the clone and out directories beside any
    other file of the record (so a run whose two files were moved away is still a run)."""
    if os.path.lexists(os.path.join(p, "ability")) and os.path.lexists(os.path.join(p, "refs.before")):
        return True
    return os.path.isdir(os.path.join(p, "clone")) and os.path.isdir(os.path.join(p, "out")) and any(os.path.lexists(os.path.join(p, m)) for m in RUN_CONTROL)


@functools.cache
def in_a_clone(p):
    """True when p lies below the clone directory of a directory that holds a run's record. A clone is the repository's content, and a repository may hold
    a docs/tmpdir or a whole docs/ability + docs/refs.before: they are not a run, and the member that edits them is not editing the record."""
    q = os.path.dirname(p)
    while q != os.path.dirname(q):
        if os.path.basename(q) == "clone" and run_like(os.path.dirname(q)):
            return True
        q = os.path.dirname(q)
    return False


def is_run(p):
    """True when the directory p is a run directory: it holds the record (run_like) and does not lie inside the clone of another run."""
    return run_like(p) and not in_a_clone(p)


@functools.cache                                     # the files do not change while one command is judged
def run_dir(path):
    """The nearest directory at or above path that `qargi local prepare` made (is_run)."""
    p = os.path.realpath(path) if path else ""
    while p and p != os.path.dirname(p):
        if is_run(p):
            return p
        p = os.path.dirname(p)
    return None


def read_class(argv):
    """The class the hook command line names: "" (none) or "read-only". Anything else is an error the caller refuses."""
    if "--class" not in argv:
        return ""
    k = argv.index("--class")
    return argv[k + 1] if k + 1 < len(argv) else None


def read_provider(argv):
    """The provider the hook command line names with --provider NAME: None when it names none, "" when the name is missing."""
    if "--provider" not in argv:
        return None
    k = argv.index("--provider")
    return argv[k + 1] if k + 1 < len(argv) else ""


CLASS = ""
CLASSES = ("", "read-only")


def is_review(run):
    """True when the member is read-only by class (its hook) or the run directory says so (its class file, or the review role). Under the class of the
    hook the run is not asked: a run whose files were moved away does not switch the class off (see review_refusal for what it holds the call to)."""
    return CLASS == "read-only" or bool(run) and (ability_of(run) == "review" or run_class(run) == "read-only")


GUARD_NEXT = {                                       # the families of refusal lib/refusals.json names (class guard): the code and the step the member takes instead; the sentence is the guard's own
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
    """reason with the code of its family. A kind of refusal that decide_call gives its own advice (MarshalReason and its subclasses) keeps its kind."""
    out = type(reason)(reason) if isinstance(reason, MarshalReason) else Coded(reason)
    out.code = code
    return out


def framed(why, text):
    """The text of a refusal as the hook gives it back: for a refusal with a code `[CODE] ` before the sentence and a `next:` line after it; any other as it is."""
    code = getattr(why, "code", None)
    return text if code is None else "[%s] %s\n  next: %s" % (code, text, GUARD_NEXT[code])


def with_code(code, text):
    """A whole refusal (text, from `qargi guard: `) of the family code, framed as framed() frames one."""
    return framed(coded(text, code), text)


NO_RUN = ("under the read-only class nothing is written or changed here: no run directory (the place of OUT and of the clone) is found from this directory, "
          "so no write can be shown to be the report; run from the clone")


RUN_CONTROL = ("ability", "class", "profile", "refs.before", "refs.after", "refs.diff", "refs.accepted", "verified", "started", "tmpdir", "applied", "repo.path", "repo.url", "cred.path", "git", "dispatch.json", "task.md", "refs.before.new")
RECORD_STAGING = tuple(s for n in RUN_CONTROL for s in ("." + n + ".pub.", n + ".tmp."))   # the starts of the names file_rewrite (lib/lib.sh) stages a record file under in its directory: the copy it publishes (.NAME.pub.XXXXXXXXXX) and the file it stages (NAME.tmp.XXXXXXXXXX), each renamed over NAME


def record_name(name):
    """True when name is a file of a run's record (RUN_CONTROL) or a name the lead stages one under before renaming it over the file (RECORD_STAGING): what a
    member writes there, the lead publishes as the record."""
    return name in RUN_CONTROL or name.startswith(RECORD_STAGING)


MKTEMP_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")   # the characters mktemp puts for the X of a template
MKTEMP_LEAST = 3                                                    # the fewest X a template of mktemp has


def glob_staged(pattern, starts, lead=False):
    """The first of starts such that the glob pattern matches a name made of it and MKTEMP_LEAST or more characters mktemp writes (MKTEMP_CHARS: the names
    file_rewrite stages under, whatever the length of its template), else None. Each reading of the pattern (glob_matcher's: fnmatch's and bash's) is read
    once into pieces of one character or a star, followed over the characters of each start (a star staying where it is as well as moving on), and what is
    left must take that many of those characters: each of its pieces matches one of them, and its pieces of one character are at most that many unless a
    star is among them. A glob such as `*.o` names none, so it is not refused for that. lead: as for glob_readings."""
    seen = {}
    for reading, bash in glob_readings(pattern, lead):
        tick()
        toks = []                                            # "*", a character (a piece of text), or the compiled expression of one character
        for kind, value in glob_parts(reading, bash):
            if kind == "text":
                toks += value
            elif kind == "*":
                toks.append(None)
            else:
                toks.append(re.compile(value, re.S))
        takes = [False] * (len(toks) + 1)                    # takes[s]: the pieces from s on match a name of MKTEMP_LEAST or more mktemp characters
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
    """The staged record name (RECORD_STAGING, as a glob) that the word base, a glob or a name, could be, else None."""
    return _staged_hit(base, _QUOTED_LEAD[0])


@functools.lru_cache(maxsize=1024)
def _staged_hit(base, lead):
    """staged_hit of base; lead: as for glob_readings."""
    if not has_glob(base):
        return next((st + "*" for st in RECORD_STAGING if base.startswith(st)), None)
    st = glob_staged(base, RECORD_STAGING, lead)
    return st and st + "*"


def control_refusal(full):
    """The reason a write to a run directory's own record is refused, or None. RUN_CONTROL is every file of the run directory that `qargi local` reads
    back or that names something it uses: the ability and class the guard is held to, the refs the run is compared with, the temporary directory prepare made
    (tmpdir: `local clean` takes the one to remove from the lead's registry, never from this file), the repository and the tip it asks whether the work is
    merged (repo.path, applied), the credential path, the git wrapper. A name the lead stages one of them under (RECORD_STAGING) is the record too: the
    bytes a member leaves there are the ones the lead publishes."""
    if record_name(os.path.basename(full)) and run_dir(os.path.dirname(full)) == os.path.dirname(full):
        return coded("%s is the run's own record (the coordinator wrote it); a member does not change it" % full, "member-run-record")
    return None


def run_dir_refusal(full):
    """The reason a write to the real path full is a write to the run directory itself, or None. A copy over the directory (`cp -r Y/. ..`), an
    extraction (`tar -C .. -xf`, `cd .. && tar xf`, `unzip -d ..`), `install -Dt ..`, a move or a link into it names no file: the files are made under the
    names they have in the source, which can be the run's record. Refused whatever way the path to it is written (`.`, `..`, a trailing `/.`, a
    relative path from where the shell is), for every member. A file with a name of its own in the run directory is the record's names (control_refusal)
    and nothing else; OUT, the clone and TMP are the member's."""
    run = run_dir(full if os.path.isdir(full) else os.path.dirname(full))
    if run and full == run:
        return coded("%s is the run directory: a copy, an extraction, a link or a move into it can make any file of the run's record; name the files in out/ or the clone" % full, "member-run-record")
    return None


def registry_records():
    """Yield records in registry order, latest last."""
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


_FILE_RUNS = [None]  # One validated snapshot through the file call's sandbox and ordinary rules.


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


@functools.cache                                     # the files do not change while one command is judged
def run_tmps(run):
    """The temporary directories of a run that are the member's (TMP): the one the lead's registry names for it, as `qargi local clean` reads it (the run's own
    tmpdir file is not read: a member can write it), and run/tmp, where prepare puts it when there is no /dev/shm."""
    real = os.path.realpath(run)
    return (os.path.join(real, "tmp"),) + tuple(t for r, t in registered_tmps() if r == real)


@functools.cache
def tmp_run(full):
    """The run whose TMP the real path full lies in, by the lead's registry, or None. TMP is usually below /dev/shm, away from the run directory, so a call made
    from a directory that is in no run is matched to its run by the path it writes. Only a directory that is a run (is_run) counts, and full must lie in the
    registered directory (never above it, never beside it). When the hook's environment carries the member mark (MEMBER_MARK: the run directory, put there when
    the member is started), only that run's TMP counts: a member of run A does not find run B by B's TMP. Without the mark the path alone names the run."""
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
    """The reason a command that removes or moves the path full takes the run directory (or a directory above it) away, with the record in it, or None."""
    run = run_dir(here)
    if run and inside(run, full):
        return coded("%s is the run directory (or holds it): its record and its clone are not for a member to remove or move" % full, "member-run-record")
    return None


class Unreadable(Exception):
    """A file the guard decides on exists and cannot be read: the call is refused with this message (main), not judged as if the file said nothing."""


def run_file(run, name):
    """The text of a run directory's class or ability file: empty when there is none (a run made before the file existed counts as a write run), and an
    Unreadable error when the file is there and cannot be read (a directory, a mode that bars it, a loop of links): that must not read as 'not read-only'."""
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


@functools.cache                                     # the files do not change while one command is judged
def ability_of(run):
    return run_file(run, "ability")


def inside(path, base):
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


_OUT = [None]                                        # the run's out directory, for a command that uses $OUT and nothing in it could set it (out_dir)
SETTERS = re.compile(r"\b(?:eval|declare|typeset|readonly|export|local|read|mapfile|readarray|getopts|let|source|env|set|printf\s+-v)\b|\$\{!|(?:^|[\s;&|(])\.\s|"
                     r"\b(?:sh|bash|zsh|dash|ksh)\b")      # what can set a variable by a name the text does not show


def out_dir(call):
    """The out directory of the run the call is made in when the command writes through $OUT or ${OUT}, the hook's environment has no OUT, and nothing in the
    command could give it a value (no other mention of the name, no eval, export, read, source, sh -c ...), else None. The task block names OUT, and a
    member that has it in its shell uses it; the guard cannot expand it and refused it. A value the command gives it is a path the guard cannot read."""
    c = call.command or ""
    if call.kind != "shell" or "OUT" in os.environ or "OUT" not in c:
        return None
    if re.search(r"(?<![A-Za-z0-9_])OUT(?![A-Za-z0-9_])", re.sub(r"\$\{OUT\}|\$OUT(?![A-Za-z0-9_])", "", c)) or SETTERS.search(c):
        return None
    run = run_dir(call.cwd)
    return os.path.join(run, "out") if run else None


# A value that comes from the host (the home directory, the value of a variable) is a name, not a pattern: key_named expands a word with the pattern characters of
# those values replaced by these private characters (they are no glob character to has_glob or to the walk of glob_walk), and puts them back as the literal
# characters where the path is used as a path (unmask) or as `[*]`, `[?]`, `[[]` where the word goes on to a glob (globform). A word that holds one of them
# itself, or expands a value that does (a file may be named with it), cannot be masked without mixing the two up: its values are escaped instead (ESCAPED)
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
    """s as it is."""
    return s


def private_views(word):
    """How a caller reads the private characters (see MASKED) in a reading of word back, as pairs of (a path, a pattern): as the pattern characters of a value
    they stood for (unmask, globform), and, when the word or a value it expands holds one of them itself (a file may be named with it), also as written, a name
    and in a pattern a character that stands for itself. The caller judges every view and refuses when one names what it guards."""
    views = ((unmask, globform),)
    return views + ((as_written, as_written),) if any(m in expand_path(word) for m in MASKED) else views


def expand_path(p, literal=False):
    """p with ~ and the variables of the environment expanded: $NAME, ${NAME}, and ${NAME<anything>} (${NAME:-x}, ${NAME%/}, ${NAME:+y}) as the value of NAME when
    the environment has it, whatever the rest says (a trimmed or defaulted value is read as the value, close enough to judge the path). Not PWD and OLDPWD (the shell
    sets those, the hook's own are another directory's), and the variables the environment lacks, which stay as written (a ${NAME...} that stays is refused
    in a write and for a key by the callers; OUT is the run's out directory, see out_dir). The target of a write or a removal reads an expansion with an
    operator as unresolved all the same (operated, unresolved_root). With literal the pattern characters (* ? [) of the home directory and of the
    values are replaced by private characters (see MASKED), so that what the caller reads as a pattern is the word's own. A caller that judges a glob reads a word
    both ways and refuses when either reading names what it guards: the masked one holds a value as the name it is (a quoted "$X", a home directory or working
    directory with [ in it), the plain one as the pattern bash makes of an unquoted $X after expanding it. When the word or a value it expands holds a private
    character itself, the literal reading escapes the pattern characters of the home directory and of the values instead (`[*]`, `[?]`, `[[]`, see ESCAPED): it is
    then a pattern in which they stand for themselves, read as written (see private_views), and the plain reading is the name."""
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
    if form and q != p and p.startswith("~"):                  # the home directory is a value too
        lead = p.split("/", 1)[0]
        q = os.path.expanduser(lead).translate(form) + p[len(lead):]
    return re.sub(r"\$(?:\{(\w+)([^{}]*)\}|(\w+))", value, q)


@functools.cache
def real_dir(d):
    """os.path.realpath(d). A path of plain names (absolute, no empty, . or .. component) is walked from the root one name at a time: a name that is a link is followed,
    and from the first name that is not there no later name can be a link, so the rest is taken as written. A long path under a directory that does not exist
    (the value of a variable built from another, `x2=$x1/b; x3=$x2/b ...`) so costs the names that exist, not all of them. Any other path is resolved as a whole."""
    if not d.startswith("/") or "//" in d or "/./" in d or "/../" in d or d.endswith(("/", "/.", "/..")):      # an empty, . or .. component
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


@functools.cache                                     # the files do not change while one command is judged
def resolve(here, p):
    """The real path of p (with ~ and environment variables expanded) as seen from the directory here. The directory part is resolved once for all the names
    in it: a name below it that is no link is the directory's real path and the name."""
    q = expand_path(p)
    head, _, base = q.rpartition("/")
    if base not in ("", ".", ".."):
        full = os.path.join(real_dir(os.path.join(here, head) if head else here if not q.startswith("/") else "/"), base)
        if not os.path.islink(full):
            return full
    return os.path.realpath(os.path.join(here, q))


def operands(words, stdin_names=False):
    """The words of a command that are its operands: no option, and no redirection with the file it names (`< r.md`, `0<r.md`, `> f`, `2>&1`, `<<< text`).
    stdin_names: the command is run by xargs, whose operands come from its standard input, so a `< FILE` may be them: only the output redirections are left out."""
    if stdin_names:
        return [t for t in words if not t.startswith("-") and not REDIR.match(t)]
    out, k = [], 0
    while k < len(words):
        t = words[k]
        if BARE_REDIR.match(t):                               # the operator alone: its target is the next word
            k += 2
            continue
        if not t.startswith("-") and not LEADING_REDIR.match(t) and not REDIR.match(t):
            out.append(t)
        k += 1
    return out


def redirect_dest(toks, k):
    """The word the redirection at toks[k] writes to, None when toks[k] is no redirection that writes a file (a duplicated descriptor, 2>&1, is not). The
    empty string is a redirection with no target in this segment: a substitution or a separator cut it off."""
    m = REDIR.match(toks[k])
    if not m:
        return None
    dest = m.group(1)
    if dest.startswith("&"):                                  # >&2 and >&- duplicate or close a descriptor; >&FILE is &>FILE
        dest = dest[1:] or (toks[k + 1] if k + 1 < len(toks) else "")
        return None if re.fullmatch(r"\d+-?|-", dest) else dest
    return dest or (toks[k + 1] if k + 1 < len(toks) else "")


def attached_dest(t):
    """The target of a redirection written inside a word (echo x>file, cmd 2>>file, x>|file), else None."""
    if ">" not in t or REDIR.match(t):
        return None
    dest = t.rsplit(">", 1)[1].lstrip("|")
    return dest if dest and not dest.startswith("&") and not re.search(r"\s", dest) else None      # a word with blanks after the > is text (a -> b)


def option_value(rest, k, names):
    """The value of the option at rest[k] when it is one of names (a long option as --name=V or --name V, a short one as -oV or -o V), else None."""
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
    """rest without the words that -e, -f, --expression and --file hand a sed or perl script (or the file of one): they are no files to change, whatever
    characters the script holds (a glob, a $, a -S)."""
    out, skip = [], False
    for t in rest:
        if skip:
            skip = False
            continue
        skip = t in ("--expression", "--file") or bool(re.match(r"^-[A-Za-z]*[ef]$", t))
        out.append(t)
    return out


ASKS_ONLY = {"split": {"--help", "--version"}, "csplit": {"--help", "--version"}, "patch": {"--help", "--version", "-v"},
             "unzip": {"-h", "-hh", "--help", "--version"}}   # the words with which a writer only prints its help or its version (patch -v is --version, unzip -h its help)


def asks_only(prog, rest, pre):
    """True when the program prog of the words rest (pre: the words before it) is a writer of ASKS_ONLY given nothing but the words that ask for its help or
    its version (its redirections apart, which are judged as any): it prints and writes nothing. xargs in front adds words of its input, so it never is."""
    words = plain_words(rest)
    return prog in ASKS_ONLY and bool(words) and all(t in ASKS_ONLY[prog] for t in words) and not any(os.path.basename(t) == "xargs" for t in pre)


def patch_tries(rest):
    """Whether these words of patch say --dry-run, and surely as an option: not as the value of the one before, nor past a word whose value is open."""
    before = ""
    for t in rest:
        if t == "--dry-run" and (not before.startswith("-") or re.fullmatch(r"-p\d+", before)):
            return True
        if t == "--" or re.search(r"[$`*?\[{]", t):
            return False
        before = t
    return False


PATCH_DIR = tuple("--directory"[:n] for n in range(4, 12))         # GNU programs take any beginning of a long option that no other one has


def write_targets(toks, i):
    """(what, destination) of everything a segment writes, by its redirections and its program (git included). A destination of "" is a redirection with no
    target left in the segment. Sources that a command removes (mv, rm) are targets too."""
    targets, gitdir = [], None
    for k, t in enumerate(toks):                       # redirections anywhere in the segment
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
            pass                                                              # split --help, patch --version, unzip -h: they print and write nothing
        elif prog in WRITERS:
            targets += [(prog, a) for a in args]
            if prog == "patch":
                targets += [(prog, v) for k in range(0 if patch_tries(rest) else len(rest)) for v in (cluster_value(rest, k, "d"), option_value(rest, k, PATCH_DIR)) if v]
            if prog == "patch" and not any(cluster_value(rest, k, "d") is not None for k in range(len(rest))):
                targets.append((prog, "."))                                   # patch writes the files the patch names, below where the shell is (or -d DIR)
        elif prog in COPIERS and args:
            targets.append((prog, args[-1]))
            if prog == "mv":
                targets += [(prog, a) for a in args[:-1]]                 # the sources are removed
            if prog == "rsync" and any(t.startswith("--remove-source") for t in rest):
                targets += [(prog, a) for a in args[:-1]]
            for k in range(len(rest)) if prog != "rsync" else ():         # -t DIR, --target-directory=DIR, -tDIR, -rt DIR, -Dt DIR (rsync -t keeps times)
                v = option_value(rest, k, ("--target-directory", "-t"))
                v = cluster_value(rest, k, "t") if v is None else v
                if v is not None:
                    targets.append((prog, v))
        elif prog in ("awk", "gawk", "mawk") and any(t in ("inplace", "-iinplace", "--include=inplace") for t in rest):    # gawk -i inplace edits its files
            targets += [("awk -i inplace", a) for a in (args if any(t in ("-f", "--file") for t in rest) else args[1:])]
        elif prog in INPLACE and any(re.match(r"^-[A-Za-z]*i", t) or t == "--in-place" or t.startswith("--in-place=") for t in rest):   # -i, -i.bak, -pi, -ni
            scripted = any(t in ("-e", "-f", "--expression", "--file") or re.match(r"^-[A-Za-z]*[ef]$", t) or t.startswith(("--expression=", "--file="))
                           or re.match(r"^-[A-Za-z]*[ef]\S", t) for t in rest)        # a script given by an option: every operand is a file (-es/a/b/ and -ifoo count too: more files, never fewer)
            files = operands(script_values_off(rest), any(os.path.basename(t) == "xargs" for t in toks[:i]))     # sed -i -e SCRIPT FILE: the script is no file
            targets += [(prog + " -i", a) for a in (files if scripted else args[1:])]
        elif prog in TARS and tar_extracts(rest):
            targets += [("tar", d) for d in tar_dirs(rest)] or [("tar", ".")]          # an archive is extracted below -C DIR, else below where the shell is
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
            targets.append((prog, args[1]))                               # uniq INPUT OUTPUT
        elif prog == "git":
            for rest, redirs in ((without_redirections(rest), False), (rest, True)):   # both readings, as git_refusal: without the redirections the shell takes out, and as written (a quoted '>x' is a word)
                opts, k = git_global(rest, redirs)
                gitdir = next((v for n, v in reversed(opts) if n == "-C" and v), None)
                chdir = git_chdir(opts)                                               # all the -C options, each against the one before it
                trees = [v for n, v in opts if n == "--work-tree" and v] + [t.split("=", 1)[1] for t in toks[:i] if t.startswith("GIT_WORK_TREE=")]
                gitdirs = [v for n, v in opts if n == "--git-dir" and v] + [t.split("=", 1)[1] for t in toks[:i] if t.startswith(GIT_PLACE_ASSIGN)]   # the repository git changes (also where its index, objects or common directory are said to be), a relative one against the -C options
                sub = rest[k] if k < len(rest) else ""
                if sub in GIT_WRITES and not (sub == "tag" and lists_tags(rest[k + 1:])):
                    new_dir, separate, sure, words = git_new_tree(sub, rest[k + 1:]) if sub in GIT_NEW_TREE else (None, [], True, [])
                    known = sure                                                      # the operands were read (no option the guard does not know): new_dir is DIR, or there is none
                    if sub == "init" and gitdirs:                                     # git init uses that git directory as the repository (git clone ignores it): the place git runs is judged too
                        sure = False
                        targets += [("git init", g) for d in (chdir, git_under(chdir, new_dir) if new_dir is not None else chdir) for g in (git_under(d, v) for v in gitdirs)]    # a relative one from the -C options, and from DIR
                    if sub == "init":
                        targets += [("git init", git_under(chdir, g)) for g in words]  # an option the guard does not know may take the next word: DIR may be any of the operands, so each is judged
                        for n, (name, _) in enumerate(opts):
                            if name == "--bare":                                      # git sets GIT_DIR to the directory the shell is in (or the -C options before --bare give) when it reads --bare, and init with no DIR writes the repository there; with a DIR it writes DIR only
                                if new_dir is None or not known:                  # no DIR, or an option the guard does not know may have taken it: the repository may be written where --bare was read
                                    sure = False
                                    targets.append(("git init", git_chdir(opts[:n]) or "."))
                    if new_dir is None or not sure:                                   # judged where git runs: the tree is made in that directory, or the operands are not known
                        targets.append(("git " + sub, gitdir or "."))
                        if chdir != gitdir:
                            targets.append(("git " + sub, chdir))
                    if new_dir is not None:                                           # git clone SRC DIR and git init DIR change DIR, a relative one against the -C options, not the shell's directory
                        targets.append(("git " + sub, git_under(chdir, new_dir)))
                    targets += [("git " + sub, git_under(chdir, d)) for d in separate]
                    targets += [("git " + sub, tree) for tree in trees]                # --work-tree DIR and GIT_WORK_TREE=DIR name where the tree is changed, as -C does
                    if sub not in ("init", "clone"):                                  # --git-dir DIR and GIT_DIR=DIR name the repository every other write changes (init has its own reading above; clone ignores them)
                        targets += [("git " + sub, git_under(chdir, g)) for g in gitdirs]
                if sub not in GIT_WRITES and git_mutates(sub, rest[k + 1:]):
                    targets.append(("git " + sub, gitdir or "."))
                    targets += [("git " + sub, tree) for tree in trees]
                    targets += [("git " + sub, git_under(chdir, g)) for g in gitdirs]
                if sub == "config":
                    targets += git_config_targets(rest[k + 1:])
                    if config_written(rest[k + 1:]) != []:                         # a write: GIT_CONFIG=FILE in front of it names the file, as --file does
                        targets += [("git config --file", t.split("=", 1)[1]) for t in toks[:i] if t.startswith("GIT_CONFIG=")]
                places = [t for t in rest[k + 1:] if not t.startswith("-")]
                if sub == "worktree" and places[1:][:1]:                      # git worktree add DIR (git clone SRC DIR and git init DIR are judged above)
                    targets.append(("git worktree", places[1]))
                for n in range(k + 1, len(rest)):                             # git log|diff|show --output=FILE, format-patch -o DIR, archive -o FILE, apply --directory=DIR
                    v = option_value(rest, n, ("--output", "--output-directory") + (("-o",) if sub in GIT_OUTPUT_DIRS else ()) + (("--directory",) if sub == "apply" else ()))
                    if v is not None:
                        targets.append(("git " + sub + " --output", v))
                if sub == "bundle" and rest[k + 1:k + 2] == ["create"] and len(rest) > k + 2:
                    targets.append(("git bundle create", rest[k + 2]))
    return targets


SPLITTERS = {                                               # split and csplit: (short options that take a value, long ones that do, long ones whose value is optional, other long ones, other short ones)
    "split": ("abClnt", ("--suffix-length", "--additional-suffix", "--bytes", "--line-bytes", "--lines", "--number", "--separator", "--filter"),
              ("--numeric-suffixes", "--hex-suffixes"), ("--elide-empty-files", "--unbuffered", "--verbose", "--help", "--version"), "dxeu"),
    "csplit": ("bfn", ("--suffix-format", "--prefix", "--digits"), (),
               ("--keep-files", "--quiet", "--silent", "--elide-empty-files", "--suppress-matched", "--help", "--version"), "ksqz"),
}
PRINTF_CONVERSION = re.compile(r"%%|%[-+ #0'\d.]*[A-Za-z]")   # csplit -b FORMAT: a conversion, which stands for the number of the file (%% for a plain %)


def split_targets(prog, rest):
    """(prog, the glob of the files it writes) for split and csplit: each file is PREFIX followed by a suffix, so a suffix can complete a protected name
    (split -a 2 with the prefix `abilit` makes `abilitty`, --additional-suffix any ending) and the files are judged as the glob PREFIX*. split [FILE [PREFIX]]
    has the prefix x, csplit FILE PATTERN... has -f PREFIX (or xx) and -b FORMAT, read with each conversion a * (a / in it names a directory below the
    prefix). The options are read as GNU getopt reads them (anywhere among the operands, a long one abbreviated, -- ends them); with one the guard does not
    know, any operand may be the prefix, and each is judged as one. With --filter split writes no file: each piece is the standard input of the command,
    which handed_strings reads."""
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
                filtered = True                                  # each piece goes to the command's standard input: split writes no file (handed_strings judges the command)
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
                if ch not in short_flags and not (prog == "split" and ch.isdigit()):     # split -100: the old spelling of -l 100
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
                   "xvfb-run": ("-e", "--error-file", "-f", "--auth-file"), "fakeroot": ("-s",)}   # the options of a wrapper that name a file it writes


def wrapper_writes(toks, i):
    """(what, file) of the files the wrappers in front of the program write themselves: WRAPPER_OUTPUTS, and flock's lock file (which it makes). A wrapper's
    own words end at the program."""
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
    """(what, file) of the files script writes: the logs of -O, -B, -I, -T and -t=FILE, and its typescript (the operand, else `typescript` where the shell
    is). util-linux makes `typescript` only when no output or input log is named (-O, -B, -I and their long forms, abbreviated too; a -T timing log is
    neither, so the typescript is still made), and asked for its version or its help (-V, -h, --version, --help) it prints them and writes nothing: neither
    adds `typescript`. A log or an operand that is named is judged in every case (with a log named, script refuses an operand and writes nothing)."""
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
    """The directory the -C options of a git command put it in, as one path text: git applies each -C in turn, the first against the directory the shell is in, and
    an absolute one (also ~ and a variable that stands for one: the shell expands them before git sees the word) starts over. None when there is none (an
    empty -C changes nothing)."""
    path = None
    for name, value in opts:
        if name == "-C" and value:
            path = git_under(path, value)
    return path


def git_under(chdir, path):
    """path as the one text that names it from the directory the shell is in, for a git command that the -C options (git_chdir) moved: a relative path is against them."""
    return path if chdir is None or expand_path(path).startswith("/") else chdir.rstrip("/") + "/" + path


def git_new_tree(sub, args):
    """(dir, separate, sure, operands) for `git clone|init ARGS` (args: the words after the subcommand): dir is the directory it makes the tree in (the last operand: git clone SRC DIR,
    git init DIR; None when there is none: the tree is then made in the directory git runs in), separate the directories --separate-git-dir names (a second place it
    writes), and sure is False when an option is not one the guard knows (a new option, or an abbreviation of one, may take the next word, and then the operands are
    not the ones read here). The last item is every word that is no option, for git init when sure is False (any of them may be DIR), else empty."""
    values, flags = GIT_NEW_TREE[sub], GIT_NEW_TREE_FLAGS[sub]
    places, separate, sure, k = [], [], True, 0
    while k < len(args):
        a = args[k]
        k += 1
        if BARE_REDIR.match(a):                                        # a redirection the other reading leaves in (a word that looks like one): it is no operand, nor is its file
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
                    name = known.pop()                                 # git takes any prefix of a long option (--separate-git, --initial, --templ) when it is the only one
            if name in values:
                if not eq:
                    value = args[k] if k < len(args) else None
                    k += 1
                if name == "--separate-git-dir" and value:
                    separate.append(value)
            elif name not in flags and not name.startswith("--no-"):
                sure = False
        else:
            for n, letter in enumerate(a[1:], 1):                      # -qb main, -bmain, -q: a cluster of letters, the first that takes a value ends it
                if "-" + letter in values:
                    if not a[n + 1:]:
                        k += 1
                    break
                if "-" + letter not in flags:
                    sure = False
    dir_ = places[-1] if places and (sub == "init" or len(places) > 1) else None
    return dir_, separate, sure, (places if sub == "init" and not sure else [])


def git_mutates(sub, args):
    """True when `git SUB ARGS` changes the repository though SUB is not one of GIT_WRITES (a subcommand that reads or writes by its arguments): bisect (it checks out
    commits), symbolic-ref with a value or -d, reflog expire|delete, hash-object -w, unpack-objects, rerere (but status, diff, remaining), commit-graph and multi-pack-index (but
    verify), pack-objects without --stdout, and lfs (all but the listing ones)."""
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
        return first not in ("status", "diff", "remaining")                     # rerere with no word records the resolutions
    if sub == "commit-graph":
        return first != "verify"
    if sub == "multi-pack-index":
        return first != "verify"
    if sub == "pack-objects":
        return "--stdout" not in args                                           # --stdout sends the pack to standard output (a redirection is judged as one); without it a pack file is written
    if sub == "lfs":
        return first not in ("ls-files", "status", "env", "version", "locks", "logs", "help")
    return False


GIT_PATHSPEC_SUBS = {"rm": (), "clean": ("-e", "--exclude"), "checkout": ("-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"),
                     "restore": ("-s", "--source", "--conflict", "--pathspec-from-file"), "mv": ()}   # the git subcommands that remove or overwrite the work-tree files their pathspecs match, with their options that take the next word
PATHSPEC = "(pathspec)"                                       # ends the name of a write by a pathspec (git rm (pathspec)): it takes away everything the pathspec matches, as rm -r does (takes_whole)
PATHSPEC_MAGIC = re.compile(r"^:(?:\(([^)]*)\)|([/!^]*):?)")     # :(top,glob)path, :/path, :!path, :/!:path: the magic before the path


def takes_whole(what):
    """True when the write `what` takes away a directory it names with everything in it (rm, mv ..., and a git pathspec, which matches every file below a directory)."""
    return what.split()[0] in DESTRUCTIVE or what.endswith(PATHSPEC)


def git_top(path):
    """The top of the work tree that holds the directory path (the nearest directory at or above its real path with a .git in it), else path."""
    d = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        if d == os.path.dirname(d):
            return path
        d = os.path.dirname(d)


GIT_CLEAN_LETTERS = set("dfinqxX")                            # the one-letter options of git clean (-e, which takes a value, apart)
GIT_CLEAN_LONG = ("--dry-run", "--exclude", "--force", "--interactive", "--quiet")   # and its long ones, which git takes by any prefix that names one alone


def git_clean_dry_run(args):
    """True when the options of `git clean ARGS` (the words after the subcommand) make it a dry run that removes nothing: -n or --dry-run (alone or among
    other letters, -nd, -dxn), not taken back by a later --no-dry-run. Only the options before -- count: a name after it (`git clean -f -- -n`) is a pathspec,
    and so is the value of -e or --exclude (`git clean -f -e -n`). -i or --interactive asks which files to remove, and an option the guard does not know may
    take the next word or change what -n does: either makes it no dry run."""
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
                n += 1                                          # --exclude PATTERN: the pattern is the next word
            continue
        for k, letter in enumerate(a[1:], 1):
            if letter == "e":
                n += 0 if a[k + 1:] else 1                      # -ePATTERN, -fe PATTERN: the rest of the word, or the next word, is the pattern
                break
            if letter not in GIT_CLEAN_LETTERS or letter == "i":
                return False
            dry = dry or letter == "n"
    return dry


PATHSPEC_MAGIC_READ = {"top", "glob", "icase", "literal", "exclude"}   # the magic words git_pathspec_targets reads; another (attr:..., prefix:...) keeps the pathspec judged as the glob of its literal head
PATHSPEC_UNREAD = re.compile(r"[$`{}()-]")       # in a pathspec: a variable, a substitution, a brace, an extglob or a private character, which git_pathspec_reaches does not read
PATHSPEC_ESCAPE = re.compile(r"\\(.)", re.S)                 # in a pathspec: a backslash and the character it makes literal (git's wildmatch)


def wild_bytes(s):
    """s with one character for each byte of it (its UTF-8 form, a byte of a name that is not UTF-8 as that byte), as git's wildmatch reads a pathspec and a
    path a byte at a time: ? matches one byte of é. None when s has a character that is no such byte or UTF-8 (a lone surrogate)."""
    try:
        return s.encode("utf-8", "surrogateescape").decode("latin-1")
    except UnicodeEncodeError:
        return None


def ascii_cases(c):
    """The character c in each case git gives it when it ignores the case: an ASCII letter in both, any other character (a byte of a name in another
    script too) only as it is."""
    return {c, c.lower(), c.upper()} if c.isascii() and c.isalpha() else {c}


def pathspec_tokens(pattern, glob, literal):
    """The pattern of a pathspec below its literal head as git's wildmatch reads it, as a list of tokens, or None for a form not read here (a class with no
    end, a range that descends, which git still matches by its first member). ("lit", c) is one character, ("one",) is ?, ("class", negated, items) is [...], ("star",) is * (inside one component under :(glob)), ("any",) is a
    ** that ends the pattern after a / (any text), ("dirs",) is **/ at the start or after a / (no text, or any text that ends with a /). Under :(glob) git
    compares the text before the first pattern character as a string and matches the rest of the pattern against the rest of the path, so a ** right after
    that text is at the start too (set**/up.sh matches setup.sh). A backslash makes the next character literal, in a class too (\\* is *, [\\]] is ]), and
    a ** right before \\/ crosses directories, as git reads them; a backslash that ends the pattern is read as itself (git matches nothing with it). A token
    matches at least what git's does: a class matches a / too, and a [:name:] in it any character. A character is a byte (wild_bytes)."""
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
                toks.append(("any",))                           # **\/: git crosses directories with it, then matches the / itself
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
                    end = pattern.find("]", j + 2)              # git ends [: at the first ], a name when :] ends it, else the [ is a member
                    if end < 0:
                        return None
                    if end > j + 2 and pattern[end - 1] == ":":
                        items.append(None)                      # a character class by name: read as any character
                        j = end + 1
                    else:
                        items.append(("[", "["))
                        j += 1
                    continue
                low, j = pattern[j], j + 1                      # a member: one character, or the one a backslash makes literal
                if low == "\\":
                    if j >= len(pattern):
                        return None
                    low, j = pattern[j], j + 1
                high = low
                if j + 1 < len(pattern) and pattern[j] == "-" and pattern[j + 1] != "]":
                    high, j = pattern[j + 1], j + 2             # a range from that member to the next one, escaped or not
                    if high == "\\":
                        if j >= len(pattern):
                            return None
                        high, j = pattern[j], j + 1
                    if high < low:
                        return None                             # a descending range: git still matches its first member ([p-a] matches p)
                items.append((low, high))
            if j >= len(pattern):
                return None
            toks.append(("class", negated, items))
            k = j + 1
    return toks


def pathspec_step(toks, states, c, glob, icase):
    """The states of the matcher of pathspec_tokens after the character c, from the states before it (closed under the tokens that match no text). With icase
    a token matches c when it matches c read with its case (git without icase) or c in another case (ascii_cases), so a negated class matches c when c in
    any case lies outside it: [!C] matches c, which git matches with the case read."""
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
        else:                                                   # any, dirs: any character stays; a / may end dirs
            hit = kind == "dirs" and c == "/"
            out.add(s)
        if hit:
            out.add(s + 1)
    return pathspec_close(toks, out)


def pathspec_close(toks, states):
    """states with every state after a token that can match no text (*, **, **/) added."""
    out, todo = set(states), list(states)
    while todo:
        s = todo.pop()
        if s < len(toks) and toks[s][0] in ("star", "any", "dirs") and s + 1 not in out:
            out.add(s + 1)
            todo.append(s + 1)
    return out


def pathspec_takes(toks, rel, glob, icase, below, prefix=False):
    """True when a pathspec pattern (pathspec_tokens, read from a directory D) takes the path rel below D or something in it: the pattern matches rel, or a
    directory above it (with or without its final /: git takes a directory it matches whole), or, when below (rel is a directory, or not there), a path
    below rel (the pattern can still match after rel/). With prefix, the last component of rel is the start of a name (the journal's siblings,
    ref-journal.jsonl.1): the pattern takes one when it can still match after it. rel is read a byte at a time (wild_bytes), as the pattern is."""
    states = pathspec_close(toks, {0})
    rel = wild_bytes(rel)
    if rel is None:
        return True
    text = rel if prefix else rel + "/"
    for n, c in enumerate(text):
        if c == "/" and len(toks) in states:
            return True                                     # the pattern matches the directory (or the file) rel[:n]
        states = pathspec_step(toks, states, c, glob, icase)
        if not states:
            return False
        if c == "/" and (n < len(rel) or below) and len(toks) in states:
            return True                                     # it matches rel[:n] + "/", a directory
    return bool(states) if prefix else below


def git_pathspec_reaches(pattern, head, glob, icase, literal=False):
    """The protected location a pathspec pattern can take, read below the real directory head of its literal head as git matches it (pathspec_tokens), None
    when it can take none, False when pathspec_tokens does not read the pattern. Checked: head itself (a pattern below a protected location takes it), every
    protected root below head by its path, the names that start like the ref journal or the registry in a state directory at or below head (journal_sibling:
    a pattern that can match such a name takes one), and the entries of head that the walk of a removal glob judges (could_take), which find a project's skills and
    agents directories and a link to a protected location: an entry that is or leads into one by itself, else each root and each skills or agents directory
    below it. Any pattern can match a path below a directory, so a protected directory is taken by * and by *.o (they match its files); a protected file only
    by a pattern that matches it or a directory above it. git also matches a pattern as the literal name it spells (a[b] names a[b] as well as ab), so
    each path is tried with both readings. The location is an absolute path: a project's skills or agents directory, which protected() names by its
    components, is given as head or as the path below head the pattern takes."""
    pattern = wild_bytes(pattern)
    toks = None if pattern is None else pathspec_tokens(pattern, glob, literal)
    if toks is None:
        return False
    readings = [toks] if literal else [toks, pathspec_tokens(pattern, glob, True)]

    def takes(rel, below, prefix=False):
        return any(pathspec_takes(t, rel, glob, icase, below, prefix) for t in readings)
    within = protected(head)
    if within:
        return within if os.path.isabs(within) else head   # a project's skills or agents directory is named by its components: give the caller a path
    roots = protected_roots()
    for r in roots:
        tick()
        if inside(r, head) and takes(os.path.relpath(r, head), not os.path.isfile(r)):
            return r
    for st in state_dirs():                                   # the files beside the ref journal and the registry named like them (journal_sibling)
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
                return root if os.path.isabs(root) else path    # the caller resolves a word against the shell's directory: a relative name would name nothing there
    return None


def git_pathspec_targets(toks, i, here):
    """[(what, word)]: what each pathspec of git rm, clean, checkout, restore and mv can reach, as a word read from the directory here. A pathspec is judged
    as a command that takes away what it names (takes_whole), as git matches it: a literal one (also :(literal), whose pattern characters are then names)
    as its path, with everything below it; one with a pattern character or a backslash (or read with its case ignored: :(icase), --icase-pathspecs,
    GIT_ICASE_PATHSPECS) by git_pathspec_reaches, which reads the pattern below its literal head as git's wildmatch does (* and ? match a / too, and under
    :(glob) ** does; \\ makes the next character literal), and is then the glob of its literal head and * (and the location it reaches) when it can take a
    protected location, else nothing. Every pathspec is matched with its case ignored (GIT_ICASE_PATHSPECS from the environment or an export, and
    core.ignorecase, are not read here), a literal one too. A pathspec with a magic word, a character or a form that is not read there, a literal one too,
    is judged as that glob, which matches a name that starts with a dot and takes every path below what it matches. It is read below the directory git runs in (-C) and below each
    work tree (--work-tree, GIT_WORK_TREE), and a pathspec of the top of the tree (:/, :(top)) also below the top of the tree that holds that directory. An
    excluding pathspec (:!, :^, :(exclude)) names nothing that is taken away, but excluding ones alone, and git clean with no pathspec, take the directory
    git runs in (.). Every word that is no option counts (a branch of checkout too: it is then judged as a path, which names nothing protected). A dry run
    of git clean (git_clean_dry_run) removes nothing and has none."""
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
        parsed.append(([], "."))                              # excluding pathspecs alone, and git clean with none, take the directory git runs in
    what, out = "git %s %s" % (sub, PATHSPEC), []
    for magic, body in parsed:
        tick()
        if "exclude" in magic:
            continue
        ci, lit, known = icase or "icase" in magic, "literal" in magic, set(magic) <= PATHSPEC_MAGIC_READ
        places = bases + ([git_top(resolve(here, chdir or "."))] if "top" in magic else [])
        plain = not (ci or has_glob(body) or ("\\" in body and not lit))   # a literal path: judged as its path, and below as one read with its case ignored
        if plain:
            out += [(what, git_under(b, body) if body else (b or ".")) for b in dict.fromkeys(places)]
            if body.lower() == body.upper():
                continue
        # A pathspec is matched with its case ignored whatever the line says: GIT_ICASE_PATHSPECS may come from the environment or an earlier export, and
        # core.ignorecase from the configuration, neither of which the guard reads. GIT_GLOB_PATHSPECS, GIT_NOGLOB_PATHSPECS and GIT_LITERAL_PATHSPECS
        # only make git match less than the default reading does. So the literal head ends before the first component with a letter (or an escape).
        comps = body.split("/")
        n = next(j for j, c in enumerate(comps + ["*"]) if has_glob(c) or "\\" in c or c.lower() != c.upper() or c == "*")
        head, tail = "/".join(comps[:n]) or ("/" if body.startswith("/") else ""), "/".join(comps[n:])
        names = [c if lit else PATHSPEC_ESCAPE.sub(r"\1", c) for c in comps]   # each component as the name it spells (\. is .)
        readable = known and not PATHSPEC_UNREAD.search(body) and not any(c in (".", "..") or (not c and j < len(comps) - 1) for j, c in enumerate(names[n:], n))
        for b in dict.fromkeys(places):
            glob_word = git_under(b, "/".join(comps[:n] + ["*"]))   # the glob of the literal head and *: every path below the head, a name with a dot first too
            head_word = git_under(b, head) if head else (b or ".")
            if not readable:
                out.append((what, glob_word))                       # a form not read here, a literal path too (git matches it with its case ignored)
                continue
            if not tail or UNKNOWN.search(head_word) or PATHSPEC_UNREAD.search(head_word) or "\\" in head_word:
                out += [] if plain else [(what, glob_word)]          # a literal path is judged as its path above
                continue
            root = git_pathspec_reaches(tail, resolve(here, head_word), "glob" in magic, True, lit)
            if root is False:
                out += [] if plain else [(what, glob_word)]
            elif root:
                out += ([] if plain else [(what, glob_word)]) + [(what, root)]
    return out


CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool", "--list", "-l", "--show-origin", "--show-scope", "--name-only"}   # git config options that only read


def git_config_targets(args):
    """What `git config ARGS` writes outside the repository: the lead's own configuration for --global and --system (~/.gitconfig, which git reads for every
    repository of the lead), and the file --file|-f names. A read (--get, --list ..., or a key alone) writes nothing."""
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
        return []                                                  # `git config --global user.name`: a key alone is a read
    return ([("git config " + scope, "~/.gitconfig")] if scope else []) + [("git config --file", f) for f in files]


def cluster_value(rest, k, letter):
    """The value of the short option LETTER when rest[k] is a cluster of short options that holds it (`-d DIR`, `-dDIR`, `-od DIR`, `-rt DIR`, `-tDIR`): the
    rest of the cluster after the letter, else the next word. None when rest[k] is no such cluster."""
    m = re.match(r"^-[A-Za-z0-9]*?" + re.escape(letter) + r"(.*)$", rest[k])
    if not m:
        return None
    return m.group(1) or (rest[k + 1] if k + 1 < len(rest) else None)


def tar_extracts(rest):
    """True when the tar command line extracts (x, --extract, --get)."""
    modes = [t.lstrip("-") for k, t in enumerate(rest) if re.match(r"^-?[A-Za-z]+$", t) and (k == 0 or t.startswith("-"))]
    return any("x" in m for m in modes) or any(t.split("=")[0] in ("--extract", "--get") for t in rest if t.startswith("--"))


def tar_dirs(rest):
    """The directories a tar command is told to extract into (-C DIR, -CDIR, --directory=DIR, --directory DIR). A cluster that holds C (`-xCf DIR x.tar`)
    leaves it open which word is the directory, so every word after it counts."""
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
    """What curl and wget write: the file or the directory an option names, else a file in the directory the shell is in (curl -O, wget); curl with no
    output option and wget -O - write to the terminal."""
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


TAG_FLAGS = {"list", "ignore-case", "omit-empty", "no-omit-empty", "color", "no-color", "column", "no-column", "no-sort", "no-format"}   # change nothing
TAG_FILTERS = {"sort", "format", "points-at", "contains", "no-contains", "merged", "no-merged"}       # list options that take a value (the next word)
TAG_CHANGES = {"annotate", "no-annotate", "sign", "no-sign", "local-user", "force", "no-force", "delete", "no-delete", "verify", "no-verify", "message", "file", "edit",
               "no-edit", "cleanup", "create-reflog", "no-create-reflog", "trailer", "no-trailer"}   # make, replace, delete or check a tag (or take a value for one)


def tag_option(name):
    """The long option of git tag that NAME (without the dashes) stands for, an exact name or a unique abbreviation among those git knows, or None."""
    known = TAG_FLAGS | TAG_FILTERS | TAG_CHANGES
    if name in known:
        return name
    found = [k for k in known if k.startswith(name)]
    return found[0] if len(found) == 1 and name else None


def lists_tags(args):
    """True when `git tag ARGS` only lists tags: -l/--list or no tag name, and no option that makes, replaces or deletes one. Read the way git reads its
    arguments: an option that takes a value (--format, --sort, --contains, --points-at, --merged ...) takes the next word, a long option may be abbreviated
    (--form, --del, --anno), words after -- are names, and an option this does not know is a change."""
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
                elif ch == "n":                              # -n[NUM]: the number is stuck to it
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
    code = None                                      # the family of GUARD_NEXT it belongs to, if any (coded)


class OwnReason(MarshalReason):
    """A refusal that carries its own advice: decide_call() prints it as it is."""


class TextReason(MarshalReason):
    """A refusal that carries its own advice, and the advice about text when the command holds a quote or a heredoc (the plain split may have read text as a command)."""


DEVICE = re.compile(r"^/dev/(?:null|zero|full|tty|stdin|stdout|stderr|fd/\d+)$")           # a device a redirection may name; /dev/shm and the rest are directories
UNKNOWN = re.compile(r"[$`*?\[]")                            # in a word: a variable, a substitution or a glob stands where the guard would read a name
OVERWRITES = {"a redirection", "tee", "cp", "install", "ln", "rsync", "dd", "sort -o", "uniq", "mv", "truncate", "sed -i", "perl -i", "git bundle create", "split", "csplit"}   # they make or replace the file they name
TOUCHERS = WRITERS | COPIERS | {"dd"}                          # the programs whose every operand is a file they change or take away (a source is moved or removed)
GIT_PLACE = re.compile(r"(?:^|/)(?:\.gitconfig|\.config/git(?:/.*)?|\.git/config|\.git/hooks(?:/.*)?|\.git/modules(?:/.*)?|\.git/worktrees(?:/.*)?|config\.worktree|"
                       r"info/attributes)$")   # what git reads its configuration and its hooks from (a submodule's and a worktree's too)
RESTRICTED_ENV = {"PATH", "ENV", "BASH_ENV", "IFS", "HOME", "SHELL", "SHELLOPTS", "CDPATH", "GLOBIGNORE", "PAGER", "EDITOR", "VISUAL", "MANPAGER", "LESSOPEN", "TMPDIR",
                  "SSH_ASKPASS", "XDG_CONFIG_HOME", "PROMPT_COMMAND", "RIPGREP_CONFIG_PATH", "NODE_OPTIONS", "RUBYOPT", "PERL5OPT", "PYTHONSTARTUP", "PYTHONPATH", "PYTHONHOME",
                  "EXINIT", "VIMINIT", "GREP_OPTIONS", "BROWSER", "PERL5LIB", "RUBYLIB", "NODE_PATH"}
RESTRICTED_ENV_PREFIX = ("GIT_", "LD_", "BASH_", "RIPGREP_")   # what a read-only tool reads its programs and options from
RESTRICTED_MSG = ("under the read-only class %s may not be assigned (inline, env, export, declare ...): the tools it runs read their programs and options from it, "
                  "so a read-only member runs with the %s it was given. A build, vet or test command with the environment it was given is not refused; leave the assignment out. "
                  "Never assign TMPDIR: command dispatch sets it to the run's TMP; in-session, check the inherited TMPDIR before a test that writes")
ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(?:\[[^=]*\])?\+?=")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def restricted_name(name):
    return name in RESTRICTED_ENV or name.startswith(RESTRICTED_ENV_PREFIX)


def env_names(toks, i):
    """The names of the variables a segment sets: VAR=x in front of the program, export|declare|typeset|readonly|local|env NAME=x, printf -v NAME, read NAME."""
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
    """The protected location a glob pattern (an absolute path with the symbolic links of its literal head followed) can name or take in, else None: component
    by component, a root's name is matched against the pattern's. A pattern that names a directory above a root counts for a command that removes or moves a
    directory whole (destructive). The paths the glob matches are judged too (glob_walk, to the end of the pattern, a name that is not there taken as the path
    it would be), each by its real path with the predicate a path written out gets (protected: the roots, the journal's siblings, a project's skills and agents
    directories found by their components): the links among them are followed, so a symbolic link the glob matches (`l*` and a link in the clone to the runtime's
    configuration directory, or to the directory of another project that holds its skills or agents directory) leads where it points, as the link written out does. The walk is bounded by the directories it looks into and the links it
    follows; of the plain entries the last component matches only those that can be protected are judged (could_protect; for a destructive command could_take,
    which adds the directories that hold a project's skills or agents directory)."""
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
    """keep of glob_walk for the write checks: which plain entries of the real directory real protected() can name (True for all, a set of names, None for
    none). All, when the directory lies in or above a protected root, is a state directory (the journal's siblings) or has a name of a project's skills or
    agents directory among its components; else, outside a run's clone, the entries named like one of those components (the first component of a project's
    skills directory, which `rm -rf proj/*` takes away with the skills in it); else none."""
    if any(inside(real, r) or inside(r, real) for r in protected_roots()) or real in state_dirs():
        return True
    if in_clone(os.path.join(real, "x")):
        return None
    names = {c for comps in resource_dirs()[0] for c in comps}
    return True if any(p in names for p in real.split(os.sep)) else names


class Entries:
    """keep of glob_walk as a set of the names of the entries of the real directory real: those in names, and each entry whose path the predicate test holds
    for, asked of a name only when the glob matches it."""
    def __init__(self, real, test, names=frozenset()):
        self.real, self.test, self.names = real, test, names

    def __contains__(self, n):
        return n in self.names or bool(self.test(os.path.join(self.real, n)))


def could_take(real, linked=False):
    """keep of glob_walk for a command that takes a directory it names away whole (rm -rf, mv, a git pathspec) or copies over it: what could_protect keeps,
    and each plain directory that holds a project's skills or agents directory at any depth (`rm -rf TOP/p*` takes the skills directory of TOP/proj, as `rm -rf TOP/proj` does)."""
    keep = could_protect(real, linked)
    return keep if keep is True or keep is None else Entries(real, holds_resource, keep)


def glob_pattern(word, here, view=(unmask, globform)):
    """The absolute pattern of a word that has a glob: the symbolic links of its literal head followed (its own pattern characters, as those of the directory the
    call is made in and of the values in the word, escaped: they are names), the rest as written. The word is expanded with literal=True (see MASKED); view is
    how its private characters are read back (see private_views)."""
    name, pattern = view
    head = word[:UNKNOWN.search(word).start()].rpartition("/")[0]
    real = glob_head(word, here, name)[1]
    return os.path.join(re.sub(r"([*?\[])", r"[\1]", real), pattern(word[len(head):].lstrip("/")))


def glob_head(word, here, name=unmask):
    """(the literal head of a word that has a glob, the components before the one with its first pattern character, read with name; its real path). An
    absolute word is read from / whatever its head: the head of `/t?p/x` is empty, and it is the root, not the directory of the call."""
    lit = name(word[:UNKNOWN.search(word).start()].rpartition("/")[0])
    return lit, os.path.realpath(lit or "/") if word.startswith("/") else os.path.realpath(os.path.join(here, lit) if lit else here)


def unreadable_target(what, dest, here, whole=True):
    """The reason a file that a command writes or takes away cannot be read from its name, or None. The shell expands a variable, a substitution, a
    brace and a glob, and the guard does not, so a name that holds one is judged by what it could be (a variable the environment has is expanded first):
    a command that makes or replaces its file (OVERWRITES) is refused when a variable or a substitution builds the file name; any command is refused when the
    name is a record file of the run (RUN_CONTROL) in a directory the guard cannot read, or a glob that matches one (`> abilit?`), by its name or by the path
    a link it matches leads to (glob_record; whole: the word is the target of a write, which may not be the run directory either). A name the lead stages a
    record file under (RECORD_STAGING) counts as one whether it is there or not: in a directory the guard cannot read, and in a run directory."""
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
            if not hit and "$" not in base and "`" not in base and run_dir(d) == d:     # a staged record file lives for a moment: its name, there or not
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
    """The refusal of a glob word one of whose matches is a record of a run, the run directory or one that holds it, else None: each path the glob matches is
    read as its real path (glob_walk, the links among the matches followed: `> l*` with a link lnk in the clone to the run's ability) and checked as the path
    written out is (control_refusal; for the target of a write, whole, run_dir_refusal; for a command that removes or moves it, destructive, run_refusal). The
    plain entries the last component matches are checked in a run directory, in the run directory of the call or a directory above it (`cp -r src/. ../ru?`),
    and below a link; elsewhere only those that are the directory of a run (another run's too: `rm -rf SCR/qargi.*` as `rm -rf SCR/qargi.abc`, which
    run_dir_refusal refuses) are checked, since the others are no record and hold no run, and their names are the ones unreadable_target compared with the record's."""
    run = run_dir(here)

    def keep(d, linked):
        return True if linked or is_run(d) or (run and inside(run, d)) else Entries(d, is_run)
    views = private_views(word)
    for c in dict.fromkeys((expand_path(word, True), expand_path(word, False))):      # each reading of the word (see expand_path)
        if UNKNOWN.search(c) and "$" not in c and "`" not in c:
            for view in views:
                for got, real in glob_walk(glob_pattern(c, here, view), keep=keep, missing=True):
                    tick()
                    why = control_refusal(real) or (run_dir_refusal(real) if whole else None) or (run_refusal(real, here) if destructive else None)
                    if why:
                        return why
    return None


def glob_root(what, dest, here):
    """The reason a glob in the file a command writes or takes away can name a protected location (skills, the pack library, credentials ...), or None."""
    if DEVICE.match(dest):
        return None
    for cand in (r for b in brace_expand(dest) for r in extglob_readings(b)):
        views = private_views(cand)
        for c in dict.fromkeys((expand_path(cand, True), expand_path(cand, False))):      # each reading of the word (see expand_path)
            if UNKNOWN.search(c) and "$" not in c and "`" not in c:
                for view in views:
                    root = glob_reaches(glob_pattern(c, here, view), takes_whole(what))
                    if root:
                        return OwnReason("%s on %s could take in %s, a protected location (skills, the pack library, credentials), through a glob; write the path out" % (what, dest, root))
    return None


def operated(m):
    """True when m, a match of VARIABLE, is an expansion with an operator: anything but a bare $NAME or ${NAME} (${X%x}, ${X#y}, ${X:0:0}, ${X/a/b}, ${X:-y},
    ${X^^}, ${X@Q}, ${X[0]}). Its value is not the variable's, whatever the line or the environment gives the name, so it is unresolved for unresolved_root."""
    return m.group(0).startswith("${") and m.group(0) != "${%s}" % m.group(1)


def unresolved_at(word):
    """The index of the first expansion in word that the guard cannot resolve, else None: a backtick, an expansion with an operator (operated), or a $ that
    is no variable the environment has (an unset $X or ${X}, $1, $@, $$, ${#X}; PWD and OLDPWD, which the shell sets, too). A bare variable the environment
    has is read as its value (expand_path)."""
    for m in re.finditer(r"[$`]", word):
        v = VARIABLE.match(word, m.start()) if m.group(0) == "$" else None
        if v is None or operated(v) or expand_path(v.group(0)) == v.group(0):
            return m.start()
    return None


def whole_reach(word, here):
    """The protected location that a word with no unresolved expansion names or holds, read as a removal of what it names and everything below it (a glob
    as each match taken whole, glob_reaches), else None."""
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
    """The protected location (a root, or a project's skills or agents directory by its components) that the literal text after the unresolved expansion
    at the start of word can name, at any place, or None: the expansion may stand for any directory, so `$X/DIR` can take a project's skills directory
    below DIR and `$X/skills` the user's. The text up to the first / ends a name (`$X.d` ends with .d), and so does the text after each later expansion
    (`$X/$Y/home` is judged by home too); a name before an expansion in the same component is no whole name and is left out. A `..` leaves a directory the
    guard cannot name: keep any protected location already reached and judge the names after it anew (`$X/../home` as home). A `.` is no name. The text
    is also read whole, every later $ and backtick a plain character, since the shell keeps a quoted one: a protected directory named `a$b` is met by
    `"$X"'/a$b/f'`, while a later expansion that only builds a name (`$X/h$Y`) is never read as a whole name of its own."""
    v = VARIABLE.match(word, at) if word[at] == "$" else None
    texts, pos = [], v.end() if v else at + 1
    m = EXPANSION_CHAR.search(word, pos)
    while m:                                                  # the literal texts between the later expansions, each after a directory the guard cannot name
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
                    continue                                  # the text ends at a directory above the location
                if all(where[k + j].endswith(p) if partial else glob_match(where[k + j], p) for j, (p, partial) in enumerate(seq[:len(where) - k])):
                    return name
        return None

    readings = [texts]
    if len(texts) > 1:                                        # and read once with every later $ and backtick a plain character: a quoted one is (a protected `a$b`)
        readings.append([word[v.end() if v else at + 1:]])
    for reading in readings:
        for n, text in enumerate(reading):
            parts = text.split("/")
            if n < len(reading) - 1:
                parts = parts[:-1]                            # the name an expansion goes on (`.cl$Y`) is no whole name
            seq = [(parts[0], True)] if parts and parts[0] else []
            for p in parts[1:]:
                if p == "..":
                    matched = matches_root(seq, reach=True)
                    if matched:
                        return matched
                    seq = []                                  # the directory above one the guard cannot name is one it cannot name either
                elif p and p != ".":
                    seq.append((p, False))
            matched = matches_root(seq, reach=False)
            if matched:
                return matched
    return None


def unresolved_root(what, dest, here, assigned=None, whole=False, unpacks=False):
    """The reason the target of a write or a removal (a source of mv, the source of ln: whole) can name a protected location through a variable or a
    substitution the guard cannot resolve, else None. A bare $NAME or ${NAME} the line assigns is read as each value the line gives it (with_assigned), never
    as the environment's (the line may change it); one whose value the line builds from a substitution, and an expansion with an operator (operated: ${X%x},
    ${X:-y}, ${!X}) whatever the line or the environment gives the name, stand for anything. A word whose values the guard can
    read is judged as written (whole: as a removal). A word with an expansion it cannot resolve is judged by its literal head and everything below it,
    whatever the command: the head itself when the expansion starts a component (`rm -rf PROJ/DIR/$X` with X empty takes PROJ/DIR, and a skills directory in it), else the
    glob of the head and * taken whole (PROJ/.cl$X as PROJ/.cl*, a name that starts with a dot too: the value may hold a /); with no head, as the
    directory the shell is in and everything below it when that directory is known (`cd PROJ/DIR && rm -rf $X`), and by the text after it (tail_meets),
    since the value may be absolute. The value may also hold `..`: the directory it starts in (the head's, or the one the shell is in) and those above it
    are judged by the protected locations they hold by name (climb_reach: `rm -rf PROJ/src/$X` with X=../SKILLS, SKILLS the project's skills directory). `rm -rf build/$X` stays allowed:
    build and the directories above it hold nothing protected, and so does `rm -rf $X` in a run's clone. A name a joined line makes unknown while
    the other gives it a value (Assigned.unknown) is judged both as unknown and as each value: the word is refused when either reading refuses it."""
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
            if word != dest:                                      # a value of the line: the word as written was judged with the environment's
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
        if not head:                                              # the value may be a name in the directory the shell is in, or absolute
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
        lit = word[:at]                                           # the directory the value starts in: the head's, or the one the shell is in
        if here == UNKNOWN_DIR and not expand_path(lit).startswith("/"):
            continue
        start = resolve(here, (lit.rstrip("/") or "/") if lit.endswith("/") else os.path.dirname(lit) or ".") if lit else here
        climbed = climb_reach(start)
        if climbed:
            return OwnReason("%s on %s could reach %s, a protected location (skills, the pack library, credentials), through a variable or a substitution the guard cannot "
                             "resolve: its value may climb with .. from %s to %s, which holds it; write the path out" % (what, dest, climbed[1], start, climbed[0]))
    return None


def climb_reach(start):
    """(a directory, the protected location it holds) for the first of the real directory start and the directories above it that holds one by name, else None:
    the value of an expansion the guard cannot resolve may hold `..` and leave the directory it starts in (`rm -rf PROJ/src/$X` with X=../SKILLS, SKILLS the project's skills directory). A
    directory holds a protected location by name when a project's skills or agents directory (resource_dirs, by its components) is right in it and not in a run's
    clone, or when a protected root lies below it; nothing deeper is looked for (holds_resource walks the directory the word names itself). The climb stops below
    the directory that is or holds the home directory: every path below the home has it above, and the home holds the user's own skills, so going on would refuse
    every such word (`rm -rf build/$X` in a run's clone stays allowed)."""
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
    """The words the shell makes of a glob word: each path it matches from the directory here (glob_walk with keep, every entry for None), written as the
    shell writes it, the word's own literal head and the names matched after it; [] for a word with no glob (or one a variable or a substitution builds). A
    glob that matches nothing stays the word as written, which the caller judges anyway. ln makes a link to such a word, read from the directory of the link too."""
    out = []
    for c, views in ((c, private_views(w)) for w in extglob_readings(word) for c in dict.fromkeys((expand_path(w, True), expand_path(w, False)))):   # each reading of the word (see expand_path, extglob_readings)
        if UNKNOWN.search(c) and "$" not in c and "`" not in c:
            for view in views:
                lit, real = glob_head(c, here, view[0])
                before = lit + "/" if lit else "/" if c.startswith("/") else ""
                for got, _ in glob_walk(glob_pattern(c, here, view), keep=keep):
                    tick()
                    out.append(before + got[len(real):].lstrip("/"))
    return out


def unknown_dir_refusal(toks, i):
    """The reason a command run in a directory the guard cannot name (after a cd to a word a variable, a substitution or a glob builds, `env -C $d`, a CDPATH) is
    refused, or None: a write to a path that is not absolute could land in the run's record, a skills directory or the pack library, and the command is judged from
    its other directories only by the paths it names in full. The target of a git command (the repository it is run in) is left."""
    for what, dest in write_targets(toks, i):
        if dest and not DEVICE.match(dest) and not dest.startswith(("/", "~", "$", "`")) and not (what.startswith("git ") and dest == "."):
            return OwnReason("%s on %s writes below a directory that a variable, a substitution or a glob built in a cd (or an env -C or a CDPATH), which the guard cannot read, so it cannot tell "
                             "where %s is; write the directory out" % (what, dest, dest))
    return None


def review_refusal(call, depth=0):
    """The reason a call is refused by what the run and the class hold a member to, or None: the record of the run is the coordinator's; under the read-only
    class (the hook's class, or the run's ability or class file) only the report and the manifest in OUT are written and the clone is not changed."""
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
        for here in dirs:                                    # a cd that may not happen leaves several: each is judged
            if (seg, here) in seen:                          # the same text from the same directory has been judged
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
            for text in handed_texts(call.command, seg, toks, i) + xargs_replaced(ps, n) if depth < 3 else ():    # sh -c STRING, split --filter, flock -c, watch, trap ...: the string is a command line of its own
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
    """The command lines a segment hands a shell, as texts to read again: the string of sh -c and eval (shell_string), and each readable string handed_strings
    finds, with the values the line gives its variables put in. A string a substitution builds is not here: bash_skill_refusal refuses it. Each is read as
    the other paths read it (as_programs): with its quotes dropped, and with them kept, as the inner shell cuts it (`sh -c "env 'X=a;b' touch F"` writes F
    in the directory, which the reading without quotes cut off as `b touch F`)."""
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
    if reading(run_dir(here)):                               # what a read-only tool runs or reads its options from is not set by a member
        bad = next((n for n in env_names(toks, i) if restricted_name(n)), None)
        if bad:
            return coded(OwnReason(RESTRICTED_MSG % (bad, bad)), "ro-env-restricted")
    ro = reading(run_dir(here))
    src_last = None                                          # cp -t DIR SRC: write_targets names SRC too (as it always did); it is read, not written
    if prog in COPIERS and prog != "rsync" and any(cluster_value(toks[i + 1:], n, "t") is not None or toks[i + 1 + n].startswith("--target-directory") for n in range(len(toks) - i - 1)):
        src_last = (operands(toks[i + 1:]) or [None])[-1]
    for what, braced in write_targets(toks, i):
        for dest in brace_expand(braced):                  # echo x > OUT/{a,../clone/b}: each word it stands for
            tick()
            why = unreadable_target(what, dest, here)
            if why:
                return why
            if ro and not DEVICE.match(dest) and UNKNOWN.search(extglob_as_glob(expand_path(dest) if what in ("git clone", "git init") else expand_path(dest).rpartition("/")[0])):   # a clone or an init makes the whole name: its last word too
                return coded(OwnReason("under the read-only class %s writes through a directory name that a variable, a substitution or a glob builds (%s), which the guard cannot read "
                                       "to tell the clone from OUT; write the path out" % (what, dest)), "ro-write-outside")
            full = resolve(here, dest)
            why = control_refusal(full) or (None if what == "git config" and dest == "." else run_dir_refusal(full))     # git config --list in the run directory reads: its "." is where it was run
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
                second = what in ("git clone", "git init", "git worktree") and inside(full, os.path.join(os.path.realpath(run), "clone"))      # a second tree made in the clone
                return coded("under the read-only class only OUT and the temporary directory (TMP) are written: nothing in the clone or anywhere else may be changed (%s into %s)"
                             % (what, dest), "ro-second-tree" if second else "ro-write-outside")
    if prog in TOUCHERS or prog == "find":                    # the sources of cp, mv and ln, and every file a command takes away, are the run's record too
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
# The directories of Claude Code, the runtime qargi was built for. They are held whatever the library says: a definition of that name that
# clashes with the shipped one (or is broken) does not load, and resource_dirs below does not skip it: it raises Unreadable, so a call that needs the roots
# is refused until the library is fixed. These two are the directories held in every case, and no definition can take them out.
CLAUDE_RESOURCE_DIRS = ((".claude", "skills"), (".claude", "agents")), ("~/.claude/skills", "~/.claude/agents")


def resource_dirs():
    """(project, user, shell): the skills and agents directories that the resources of every provider definition name (the shipped ones and the
    library's, every surface), and those of Claude Code. project: tuples of path components (".claude/skills" is (".claude", "skills")),
    found anywhere in a path; user: real directories below the home. A path that cannot be one (absolute, with .., a user path not below
    ~/) is left out. shell: what resources.shell of each definition says of the files the runtime's shell reads before each command, as
    (its directory below the home or None, the variable that moves it or None, the directories below it, the variables that name a file); see
    shell_setup_roots. Read once per call of the hook. A definition that does not load (unreadable, a name clash, a name that disagrees with
    its directory) leaves directories the guard cannot know, so a call that needs the roots (one that writes, or reads a protected place) is refused
    with a message naming the definitions and the cause (Unreadable); a call that needs no roots (ls, git status) is not asked."""
    if not _RESOURCE_DIRS:
        provider = _provider()
        home = os.path.expanduser("~")
        project = [tuple(c) for c in CLAUDE_RESOURCE_DIRS[0]]
        user = [os.path.join(home, u[2:]) for u in CLAUDE_RESOURCE_DIRS[1]]
        skipped, shell = [], []
        for name in provider.names():
            try:
                defs = list(provider.definitions_unsealed(name).values())   # unsealed or changed packs too: what they name stays protected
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
SHELL_FILE_ENV = ("BASH_ENV",)                               # bash reads the file this names before it runs a command line (a non-interactive shell: the one a runtime starts for each command)


def shell_spec(sh, home):
    """(the runtime's directory below the home or None, the variable that moves it or None, the directories below it, the variables that name a file) of a
    resources.shell: what cannot be one is left out (a user_dir not below ~/, a directory that is absolute or climbs with .., a name that is no variable)."""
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
    """The variables the shell setup files are found by (shell_setup_roots): those the definitions name, and SHELL_FILE_ENV."""
    return tuple(n for base, env, dirs, files in resource_dirs()[2] for n in ((env,) if env else ()) + files) + SHELL_FILE_ENV


def shell_setup_roots():
    """The files the shell of a runtime's session reads before each command (real paths): each directory of a definition's resources.shell below the
    runtime's own directory (user_dir, below the home) and below the directory the variable user_dir_env names when the environment sets it (both:
    the hook's environment is the member's, and the lead's runtime may keep its own elsewhere), each file a variable of file_env names, and the file
    BASH_ENV names (SHELL_FILE_ENV). A variable that is unset or empty names nothing, and neither does one that names a directory (no shell reads a
    directory as a file of commands); a relative value is read from the directory of the hook. An alias, a function or a shell option written to one of
    them changes what every later command does, while the guard judges a command by its text."""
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
    """The locations whose content is a skill, the library of them, a credential or the install record (real paths). Worked out once per
    environment (a command of thousands of segments asks for every one)."""
    key = tuple(os.environ.get(k) for k in ("HOME", "QARGI_CONF", "QARGI_HOME", "QARGI_STATE", "XDG_CONFIG_HOME") + shell_env_names())
    if key not in _ROOTS:
        _ROOTS[key] = _protected_roots()
    return _ROOTS[key]


def managed_places(P, home):
    """What --managed tells the member, its project and its class by."""
    return {os.path.join(conf, name) for conf in conf_dirs(P, home) for name in ("agents.json", "projects", "roles")} if MANAGED[0] else set()


UNPACKERS = {"tar", "unzip", "patch"}                        # what they write is named in a file that the guard does not read


def unpacked_over(what, full):
    """The place of managed_places below the directory full, when `what` unpacks into it, or None."""
    if not MANAGED[0] or what not in UNPACKERS:
        return None
    import paths as P                                         # protected_roots put the directory on the path
    return next((r for r in sorted(managed_places(P, os.path.expanduser("~"))) if inside(real_dir(r), full) or inside(r, full)), None)


def _protected_roots():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P                                     # here, not at the top: an import failure is then a refusal (see main)
    home = os.path.expanduser("~")
    # the library where the data lives, the default and the QARGI_HOME one beside an override
    # Besides the library, only the credentials, the install records of each configuration directory (install.json, the manifests in
    # install.d/ and the lock install.lock beside it) and the allowlists of qargi secret-scan (secret-scan/PROJECT.allow: an entry a member
    # wrote there would let its own finding pass the scan) and the owner's lasting rules (preferences/, qargi prefs):
    # not the rest of <conf> (instances, agents, projects, profiles), which qargi verbs a member runs legitimately change.
    # The user's skills and agents directories are the ones the definitions name. No resource names a plugins directory yet, so the one
    # of Claude Code is kept here.
    roots = set(resource_dirs()[1]) | {os.path.join(home, ".claude", "plugins")}
    # (the live configuration directory is one of these: QARGI_CONF, QARGI_HOME/config or ~/.qargi/config)
    for conf in conf_dirs(P, home):
        roots.update(os.path.join(conf, name) for name in ("packs", "credentials", "install.json", "install.d", "install.lock", "secret-scan", "preferences"))
    roots.update(managed_places(P, home))
    roots.add(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "anthropic"))   # the ant profiles and logins
    # the installed copy of the tool: ~/.claude/skills/qargi-* are links into it, and a write through such a link resolves
    # here, so it must be a root itself (it holds the skills, the member definition and the roles a member is launched with)
    installed = P.installed_tool_root()
    if installed:
        roots.add(installed)
    roots.update(render_roots(P, home))                        # the renders a runtime loads
    roots.update(gate_state_roots(P, home))                    # the render gate's key, envelopes, journals and held chains (lib/render_gate.py); a read below it is refused too (Gated)
    roots.update(providers_state_roots(P, home))
    roots.update(feature_roots(P, home))
    roots.update(state_sub("campaigns", P, home))
    roots.update(state_sub("media", P, home))                  # the judge salt, the pending files and the judge log (lib/medium_judge.py); a read of media/judge is refused too (Judged)
    roots.update(state_sub("grants", P, home))                 # the grants, their use ledger and the grantee keys below grants/keys (a read below grants/keys is refused too, GrantKeyed); the lead's own, never a member's
    roots.update(state_sub("artifacts", P, home))              # the artifact store (lib/artifact.py): its objects and its index; a read below it is refused too (Stored)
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
    lead = lead_files(home)                                   # the skills, the library and the like first: a refusal names the most specific reason
    return sorted(r for r in {os.path.realpath(r) for r in roots} if r not in lead) + sorted(lead)


LEAD_FILES = (".claude/settings.json", ".claude/settings.local.json", ".claude/CLAUDE.md", ".claude.json", ".claude/commands", ".claude/hooks", ".bashrc", ".bash_profile",
              ".bash_login", ".profile", ".zshrc", ".zshenv", ".zprofile", ".ssh/config", ".ssh/authorized_keys")   # the settings and startup files of the lead's own session


def lead_files(home=None):
    """The lead's own session settings (~/.claude/settings.json, CLAUDE.md, commands/, hooks/, ~/.claude.json) and the files its shell and ssh read at start
    (~/.bashrc ... ~/.ssh/config): a hook, a command or a program set there runs in the lead's session (real paths). The skills and agents directories are
    the provider definitions' own (resource_dirs); the rest of ~/.claude (projects, todos ...) is the runtime's working space and stays open, apart from
    the files its shell reads before each command that the definitions name (shell_setup_roots)."""
    home = home or os.path.expanduser("~")
    return {os.path.realpath(os.path.join(home, f)) for f in LEAD_FILES}


def lead_roots(home=None):
    """The lead's own git configuration: ~/.gitconfig, ~/.config/git (also below XDG_CONFIG_HOME) and ~/.git. Git reads them for every repository of the lead, and an
    alias, a hook path or a program set there runs in the lead's own commands (real paths, so a link to them is followed)."""
    home = home or os.path.expanduser("~")
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return {os.path.realpath(r) for r in (os.path.join(home, ".gitconfig"), os.path.join(home, ".config", "git"), os.path.join(xdg, "git"), os.path.join(home, ".git"))}


def state_sub(name, P=None, home=None):
    """The directory `name` of the state, in each of the places qargi keeps it: QARGI_STATE, else <root>/state, and the default ~/.qargi/state beside an override
    (real paths, so a link into it is followed)."""
    if P is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths as P
    home = home or os.path.expanduser("~")
    return {os.path.realpath(os.path.join(st, name)) for st in (P.state(), os.path.join(P.root(), "state"), os.path.join(home, ".qargi", "state"))}


def render_roots(P=None, home=None):
    """The render/ directory of the state: where the renders of every runtime go (state/render/<project>/<runtime>: skills, tools and members as a runtime loads
    them)."""
    return state_sub("render", P, home)


def gate_state_roots(P=None, home=None):
    """The render-gate/ directory of the state: the render gate's private key, the envelopes, their intent journals and held receipt chains
    (lib/render_gate.py). Written by the lead's qargi render alone; a read below it is refused too (Gated, GateKeyed)."""
    return state_sub("render-gate", P, home)


def providers_state_roots(P=None, home=None):
    """The providers/ directory of the state: the verification records (verified.json) that decide which capabilities of a library runtime count. Written only by
    `provider check` and `provider attest`."""
    return state_sub("providers", P, home)


def feature_roots(P=None, home=None):
    """The features/ directory of the state: the marshal's record of each open feature."""
    return state_sub("features", P, home)


def lead_state_roots(P=None, home=None):
    """The handoff/ and busy/ directories of the state: when the lead's last handoff note was written, and the whole-suite runs in progress. `qargi lead
    compact-check` reads both to say whether a compact is safe, so a member must not write them."""
    return state_sub("handoff", P, home) | state_sub("busy", P, home)


def lead_import_roots(P=None, home=None):
    """The lead-state/ directory of the state: the record of each import of a lead's state bundle (which steps are done, so a resumed import never
    redoes one), the import's lock and the release records it archived as facts (lib/lead_state.py). A member must not write them: a step marked
    done there is a step the next import skips."""
    return state_sub("lead-state", P, home)


def saved_runs_roots(P=None, home=None):
    """The runs/ directory of the state: the copies `qargi local verify` saves of a passed run (its OUT, its snapshots, its record), which
    `qargi review apply --from-saved` applies after the run directory is lost. A member must not plant or change one."""
    return state_sub("runs", P, home)


def scrub_ok_roots(P=None, home=None):
    """The scrub_ok/ directory of the state: the record `qargi review check` writes for the series whose declared scrub passed, which `qargi review apply` takes
    as the scrub done. A member must not write one (it could name a series that never passed)."""
    return state_sub("scrub_ok", P, home)


def attempts_roots(P=None, home=None):
    """The attempts/ directory of the state: the lifecycle record of each run (lib/attempts.py), with the snapshots verify and clean compare the refs with, what was
    dispatched and whether it ended. A member must not change one: it would move the baseline its own ref check stands on, or say that it had ended."""
    return state_sub("attempts", P, home)


def approved_roots(P=None, home=None):
    """The approved/ directory of the state: the copies of the answers the lead approved by setting them (approved/owned-refs.json, lib/owned_approval.py), which
    `qargi local clean` compares the stored answers with. The answers themselves lie in the configuration, which a member may be able to write, so the copy is what holds."""
    return state_sub("approved", P, home)


def history_roots(P=None, home=None):
    """The history/, suite-logs/, suite-queue/ and suite-remote/ directories of the state: the history of the whole-suite runs and of the review reports
    (STATE/history/PROJECT.jsonl), the logs of the runs it cites, the lock, the holder and the waiters of the queue of the whole-suite runs, and the runs made for other hosts with
    their requests and signed results (`qargi suite serve`). They are the lead's evidence (`qargi history`) and the lead's slot (`qargi suite status`), so a member must not plant or
    change a line, a log, a waiter, a request or a result."""
    return state_sub("history", P, home) | state_sub("suite-logs", P, home) | state_sub("suite-queue", P, home) | state_sub("suite-remote", P, home)


def resume_roots(P=None, home=None):
    """The task-checks/, finish-intent/, apply/ and push-requests/ directories of the state: the verdicts a merge asks for, the push requests with their answers, and the records the resumable verbs keep (the finishing verbs of a feature and a release write finish-intent/
    before their first push, review apply writes apply/ before it makes the branch), which a re-run completes from. A member must not plant or change one."""
    return state_sub("finish-intent", P, home) | state_sub("apply", P, home) | state_sub("push-requests", P, home) | state_sub("task-checks", P, home)


def intake_roots(P=None, home=None):
    """The capabilities/, research/ and packs/ directories of the state: the lead's records of capability needs (STATE/capabilities/PROJECT.jsonl), of research (its
    cache, its reports, its fetch log and the quotes the owner asked for) and of the pack origins' last check (STATE/packs/origin-check.json). A member does not
    write them: a planted record would be a need, a report or a check the lead never made."""
    return state_sub("capabilities", P, home) | state_sub("research", P, home) | state_sub("packs", P, home)


def backup_roots(P=None, home=None):
    """The backups/checkout/ directory of the state: where an archive of a checkout's unmanaged files (packs check --archive-unmanaged, packs_audit.py archive-apply)
    moves them, with the record of the move. A member does not write it: a planted or changed backup is what a restore would put back."""
    return state_sub(os.path.join("backups", "checkout"), P, home)


def plans_roots(P=None, home=None):
    """The plans/ directory of the state: the record of each plan a verb printed a token for (STATE/plans/TOKEN.json, written by lib/refusal.py),
    which `qargi plan show` prints and the refusal of a stale token reads to name what moved. A member does not write it: a planted or changed record
    would tell the lead a plan that no verb made."""
    return state_sub("plans", P, home)


def switch_roots(P=None, home=None):
    """The marshal/ directory of the state: the per-project `.enabled` switch files of the shared-refs backend."""
    return state_sub("marshal", P, home)


def memory_roots(P=None, home=None):
    """The memory tiers qargi keeps by default: <root>/memory (project, shared and system) and ~/.qargi/memory. Reading stays allowed; a tier placed elsewhere by
    the project's answers is not guarded."""
    if P is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths as P
    home = home or os.path.expanduser("~")
    return {os.path.realpath(os.path.join(r, "memory")) for r in (P.root(), os.path.join(home, ".qargi"))}


JOURNAL = "ref-journal.jsonl"
VERIFY_ENV = "verify-env.json"                               # the declaration of verify.environment the lead last accepted (lib/suite_env.py approved), which feature and release verify compare the answers with
AUDIT = "audit.log"                                          # the audit log: what the lead's verbs did and by whose words, and the former commits of refs clean accepted
REGISTRY = "local-runs.jsonl"                                # the lead's registry of local runs: which temporary directory `qargi local clean` removes for each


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


STATE_RECORDS = (JOURNAL, REGISTRY, VERIFY_ENV, AUDIT)       # the single files of the state a member does not write, each with its lock and the files named like it


def journal_roots(P=None, home=None):
    """The files of STATE_RECORDS in the state (the lead's ref journal, the registry of local runs ...) and the lock of each (real paths). Rotated and temporary files next to
    them are found by journal_sibling. Trusted only as far as the state directory is: see the module docstring."""
    return {os.path.join(st, n) for st in state_dirs(P, home) for r in STATE_RECORDS for n in (r, r + ".lock")}


def journal_sibling(full):
    """The root of STATE_RECORDS when full is a file next to it named like it (ref-journal.jsonl.1, .tmp, ...), else None."""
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
    """The credentials directories (real paths) that may hold the lead's signing key, found like the protected roots (once per call of the hook)."""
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
    """True when the real path full is a credentials directory with a signing key in it: a search that walks down from it reaches the key (one that starts below it,
    or above it, at the home directory, does not name it)."""
    return any(full == d and has_key_file(d) for d in key_dirs())


class _StubNames:
    """The plain entries named as an owner's handle file (OWNER_STUB, not a .pub), as keep of glob_walk takes a set of names: `cat DIR/qargi-owner-*` finds them."""
    def __contains__(self, n):
        return n.startswith(OWNER_STUB) and not n.endswith(".pub")


STUB_NAMES = _StubNames()


def near_key(real, linked=False):
    """keep of glob_walk for the key checks: every plain entry of a credentials directory or of a directory above one (one of them can be the key, the directory
    that holds it or one above it); elsewhere only the entries named as an owner's handle file (STUB_NAMES: a plain entry there is no other key and holds none;
    a link there is followed)."""
    return True if any(inside(d, real) for d in key_dirs()) or near_sealed(real) else STUB_NAMES


def has_key_file(d):
    try:
        return any(n.startswith(KEY_PREFIXES) for n in os.listdir(d))
    except OSError:
        return False


# --- what a member is never handed: the research quote text (lib/research.py keeps it in STATE/research/quotes, reports and cache) and the lead's judge state
# (lib/medium_judge.py keeps the judge salt, the pending files the key of a judge's brief is rebuilt from, and the judge log in STATE/media/judge). A read below
# any of these sealed directories is refused as a read of the key is, each with a reason of its own; so is a read below the lead's artifact store (STATE/artifacts,
# lib/artifact.py), which a member never reads

_SEALED = []


class Sealed(str):
    """What key_named gives back for a word that reads a sealed directory of the state and not the signing key: the word, marked for the reason of that directory
    (WHAT, the end of the sentence after the program and the word). PARENT: a search, or a word with a variable, that starts at the directory right above it
    reaches it (below_sealed); false where that directory is the state itself. FILE: the entry is one file (the gate's key), not a directory: the file itself is
    what is sealed (and the temporary file beside it that its making writes), not what is below it."""
    WHAT = ""
    PARENT = True
    FILE = False

    @classmethod
    def under(cls, full, q):
        """True when the real path full is what the sealed entry q seals: a path below the directory q (q itself holds no text), or the file q (and a
        temporary file of its making, .NAME.PID.RANDOM beside it)."""
        if not cls.FILE:
            return full != q and inside(full, q)
        return full == q or (os.path.dirname(full) == os.path.dirname(q) and os.path.basename(full).startswith("." + os.path.basename(q) + "."))

    @classmethod
    def there(cls, q):
        """True when the sealed entry q is there: the directory, or the file."""
        return os.path.exists(q) if cls.FILE else os.path.isdir(q)

    @classmethod
    def named(cls, text, q):
        """True when the text of a program (python -c "open('...')") names a path of the sealed entry q: below the directory, or the file."""
        return (q in text) if cls.FILE else (q + os.sep in text)

    def refusal(self, prog, tool=None):
        return OwnReason("%s on %s %s" % (tool or prog or "a redirection", self, self.WHAT))


class Quoted(Sealed):
    """A word that reads the research quote text (STATE/research/quotes, reports or cache)."""
    WHAT = ("would read research quote text (research/quotes, reports or cache of the state), or names a path there the guard cannot read to the end; "
            "a member is never handed quote text: report in your task output what you need from the research, and the lead gives you its signals and counts")


class Judged(Sealed):
    """A word that reads the lead's judge state (STATE/media/judge: the judge salt, the pending files and the judge log)."""
    WHAT = ("would read the lead's judge state (media/judge of the state: the judge salt, the pending files and the judge log), or names a path there the guard "
            "cannot read to the end; a member never reads what the key of a judge's brief is rebuilt from: report in your task output what you need, and the lead "
            "runs the judge's verbs")


class Stored(Sealed):
    """A word that reads the lead's artifact store (STATE/artifacts: its objects and the index of their imports)."""
    WHAT = ("would read the lead's artifact store (artifacts of the state: the objects and their index), or names a path there the guard cannot read to the end; "
            "a member never reads the store: check a pointer with qargi artifact check, which reads no store in a member's run, report the file in your task "
            "output, and the lead imports it and checks it against the store")
    PARENT = False                     # the directory above it is the state itself: STATE/$X is no word that reads the store


class GrantKeyed(Sealed):
    """A word that reads a grantee's key below grants/keys of the state (the credentials/grantee_* keys have their own refusal, key_refusal_text)."""
    WHAT = ("would read a grantee's key (grants/keys of the state), or names a path there the guard cannot read to the end; a grant is used only by the lead whose key "
            "it names, and a member holds none: report in your task output what you need")


class Gated(Sealed):
    """A word that reads the render gate's state (STATE/render-gate: the envelopes, the intent journals and the held receipt chains of each envelope;
    the key has a reason of its own, GateKeyed)."""
    WHAT = ("would read the render gate's state (render-gate of the state: the envelopes, the intent journals and the held receipt chains), or names a path there "
            "the guard cannot read to the end; a member never reads or writes what the gate signs and verifies with: report in your task output what you need, "
            "and the lead runs the gate")
    PARENT = False                     # the directory above it is the state itself: STATE/$X is no word that reads the gate's state


class GateKeyed(Gated):
    """A word that reads the render gate's private key (STATE/render-gate/gate_ed25519)."""
    WHAT = ("would read the render gate's private key (render-gate/gate_ed25519 of the state), or names a path there the guard cannot read to the end; "
            "a member never reads or writes what the gate signs and verifies with: report in your task output what you need, and the lead runs the gate")
    FILE = True


class OwnerKeyed(Sealed):
    """A word that reads an owner key file: the private key file a project's answers name (release.sign.key, a software key or a security key's handle file),
    the directory of the first sitting (~/owner-keys, docs/flow/owner-keys-sitting.md) or a file named as that page names the handle files (qargi-owner-*, not
    its .pub), wherever it lies (owner_stub)."""
    WHAT = ("would read an owner key file (the key file release.sign.key of a project's answers names, the directory of the first sitting ~/owner-keys, or a "
            "security key's handle file named qargi-owner-*), or names a path there the guard cannot read to the end; only the owner signs, at their own terminal "
            "(a passphrase-encrypted software key read by a member can be guessed offline): report in your task output what you need")
    FILE = True
    PARENT = False                     # the directory above is any directory (the home itself for ~/owner-keys): a search there is refused only while the key is there (holds_sealed)


class OwnerKeyDir(OwnerKeyed):
    """A word that reads below the directory of the first sitting (~/owner-keys): the handle files, the public halves and what a recovery wrote."""
    FILE = False


OWNER_STUB = "qargi-owner-"                                 # the name the first sitting gives the owner's handle files (qargi-owner-1, qargi-owner-2), their public halves end in .pub
OWNER_SITTING = "owner-keys"                                # the directory of the first sitting, below the home


def owner_homes():
    """The home directories a ~/ of the owner's answers and the sitting's ~/owner-keys are read in: HOME, and the home of this user's account entry."""
    homes = {os.path.expanduser("~")}
    try:
        import pwd
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        pass
    return {h for h in homes if h and h.startswith("/")}


def owner_key_files(P=None):
    """The real paths of the owner key files the project answers name, release.sign.key of each answers file in every configuration directory (conf_dirs),
    ~/ read in each of owner_homes(). The key of `release sign-tag --key FILE` is given at the owner's terminal and recorded nowhere: owner_stub and the
    sitting's directory are what name it."""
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
    """True when the real path full is a file named as the first sitting names an owner's handle file (qargi-owner-*, not a .pub): read by no member, wherever
    it lies. Only a file that is there counts, so a word that is text (grep qargi-owner-1 docs) is no read of one."""
    b = os.path.basename(full)
    return b.startswith(OWNER_STUB) and not b.endswith(".pub") and os.path.isfile(full)


def holds_stub(full):
    """True when the real path full is a directory with an owner's handle file in it (owner_stub): a recursive reader or a search named on it reads the file."""
    try:
        return os.path.isdir(full) and any(owner_stub(os.path.join(full, n)) for n in os.listdir(full) if n.startswith(OWNER_STUB))
    except OSError:
        return False


def sealed_dirs():
    """The sealed directories of the state (real paths), each with the class of its reason, the quote text first: research/quotes (the files --quotes writes),
    research/reports (each report keeps its bounded quotes, text and all) and research/cache (each cached page keeps the quotes its parser kept), Quoted; and
    media/judge (the judge salt, mode 600, the pending files, each with the nonce and the commitment of a judge's brief, and the judge log), Judged; and
    artifacts (the objects of the artifact store and their index), Stored; and grants/keys (the keys of the grantees), GrantKeyed; and the render gate's state: the file render-gate/gate_ed25519 (its private key,
    GateKeyed, first, so that its reason is the key's) and the directory render-gate (the envelopes, the intent journals and the held receipt chains, Gated).
    Found like the other state directories (once per call). And the owner's key files, which lie outside qargi's directories: each file release.sign.key of a
    project's answers names (OwnerKeyed) and the directory of the first sitting, ~/owner-keys (OwnerKeyDir); a handle file named qargi-owner-* elsewhere is
    found by its name (owner_stub)."""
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
    """The reason class (Quoted, Judged, Stored, Gated, OwnerKeyed) when the real path full lies below a sealed directory or is a sealed file, or is an owner's
    handle file by its name (owner_stub), else None (the directory itself holds no text: ls and cd stay allowed)."""
    return next((k for q, k in sealed_dirs().items() if k.under(full, q)), None) or (OwnerKeyed if owner_stub(full) else None)


def holds_sealed(full):
    """The reason class when the real path full is a sealed directory or file that is there, or a directory above one (a recursive reader named on it carries what it
    holds along), else None."""
    return next((k for q, k in sealed_dirs().items() if inside(q, full) and k.there(q)), None) or (OwnerKeyed if holds_stub(full) else None)


def below_sealed(full):
    """The reason class when a search that walks down from the real path full reaches a sealed directory from where it starts: the directory itself, a directory
    below one, or the directory right above it (research/, media/; not the state above artifacts/ and render-gate/: PARENT), else None. A search that starts higher (the
    state, the home directory) reaches them too, unlike a search above the key's directory: the recursive checks ask holds_sealed for that."""
    return next((k for q, k in sealed_dirs().items() if inside(full, q) or (k.PARENT and full == os.path.dirname(q))), None) or (OwnerKeyed if holds_stub(full) else None)


def near_sealed(real):
    """near_key for the sealed directories: every plain entry of one, of a directory below one or of a directory above one."""
    return any(inside(real, q) or inside(q, real) for q in sealed_dirs())


def glob_walk(pattern, here=None, keep=None, missing=False):
    """The paths a glob pattern names, as (the path, its real path), found by reading each directory the pattern needs once (os.scandir). The real path is
    carried down the walk: an entry that is no symbolic link is the real path of its directory and its name, so only the links are followed (os.path.realpath),
    one in the last component as one in a directory component, and every link the pattern matches is returned. keep says which plain entries the last component
    matches are returned: keep(R, linked), for the real path R of the directory they are in and whether a link was followed on the way to it, is True (all), a set
    of names (those), or None (none: the caller judges them otherwise, such as by the names the pattern shows when no link was followed). What bounds the walk
    is what costs: past GLOB_DIRS directories looked into (each one read, and each one a literal name is looked up in) or GLOB_LINKS links followed the pattern
    is refused (TooBroad, so `/*/*/*/*/*/*` costs a refusal and not minutes); a plain entry costs only its reading, bounded by GLOB_ENTRIES in all, a cost bound
    far above an ordinary tree, and the time budget is watched on the way. With missing, a literal name that is not there ends the walk with the path it would
    be (the file a write makes). Names that start with a dot are matched too, which is more than the shell does by default. A pattern that does
    not start with a / is read from the directory here, which is a literal path: only the components of the pattern are matched, never the ones of here (a
    directory named `[sq]*odd` is not a pattern for itself). A . or .. component is the directory or its parent, as the kernel reads it after a link before it."""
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
        if match is None:                                    # no name is that long
            return
        try:
            it = os.scandir(real)
        except OSError:
            return
        plain = True if rest else keep(real, linked)         # in a directory component every plain directory it matches is gone into
        with it:
            for e in it:
                scanned[0] -= 1
                if scanned[0] < 0:
                    raise TooBroad("more than %d directory entries to read" % GLOB_ENTRIES)
                if not scanned[0] % 256:
                    tick()
                n = e.name
                link = e.is_symlink()
                if link:                                     # the only entries that can lead elsewhere
                    if not match(n):
                        continue
                    got = follow(os.path.join(real, n))
                    if rest and not os.path.isdir(got):
                        continue
                elif plain is None or not match(n) or (plain is not True and n not in plain):
                    continue
                elif rest and not e.is_dir(follow_symlinks=False):     # nothing is below a file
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
    """The words a simple shell brace expression stands for (a{b,c}d -> abd, acd); one level per pass. A word that stands for more than limit words is
    refused (TooManyBraces), and so are braces that together stand for more than MAX_BRACE_WORK: cutting the list would leave the words past it unchecked."""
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


TRIMMED = re.compile(r"\$\{\w+(?:%%?|##?)[^{}]*\}")       # ${NAME%PATTERN}, ${NAME%%PATTERN}, ${NAME#PATTERN}, ${NAME##PATTERN}: a part of the variable's own value
PARAM_HEAD = re.compile(r"\$\{[!#]?(?:-?\w+|[@*#?!$-])(?:\[[^\]]*\])?(?::?[-+=?])?")   # the start of a parameter expansion: ${NAME}, ${NAME[@]}, ${PIPESTATUS[0]}, ${!NAME[@]}, ${#NAME[@]}, ${NAME:-, ${NAME[@]+, ${NAME:?, and ${-NAME[@]} (key_named's mark of a name the line makes unknown); its subscript and operator are no glob


UNREAD = re.compile(r"[$`]|[?*+@!]\(")                    # in a word: a variable, a substitution (both forms) or an extglob pattern, which makes a name the guard does not know
EXTGLOB = re.compile(r"[?*+@!]\([^()]*\)")                # an extglob pattern (?(a|b) *(..) +(..) @(..) !(..)), read as the glob * that holds every name it could stand for


def has_glob(s):
    """True when s has a glob character (the same as re.search(r"[*?\\[]", s), which reads a long word slowly)."""
    return "*" in s or "?" in s or "[" in s


SET_OPERATION = re.compile(r"([&~|])")                     # glob_class: a character re would read as a set operation in a class (&&, ~~, ||)


def glob_class(body):
    """The regular expression of a closed bracket class whose text between [ and ] is body, as fnmatch.translate writes it: a range whose end is below its
    start is taken out the way fnmatch takes it out (the range's two ends and the - between them go, and the rest of the two chunks is joined), a - and a
    backslash are escaped, a leading ! negates. fnmatch joins those chunks by copying the merged text once per range taken out, the square of the class's
    length; here each chunk is copied once (a merged chunk is held as pieces, the first of them read from an offset)."""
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
        merged, cur = [], [[chunks[-1], 0]]                  # cur: the chunk being merged into, as [text, offset] pieces, the first piece last
        for prev in reversed(chunks[:-1]):
            top = cur[-1]
            if cur and prev[-1] > top[0][top[1]]:          # an empty range: prev[:-1] + cur[1:]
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
WIDE_CLASSES = {"alpha", "upper", "lower", "alnum", "space", "blank", "punct", "graph", "print", "cntrl", "word"}   # a locale may count characters past ASCII in them


def bash_bracket(pattern, i, ends):
    """bash's reading of the bracket at pattern[i] (glob_translate with bash): (its regular expression, the index of its closing ]) when bash reads it
    otherwise than fnmatch, ("\\[", i) when bash finds no closing ] (a plain [), else None (fnmatch's reading is bash's). bash reads [^...] as [!...], and
    inside a bracket [:NAME:] as a POSIX class, [=c=] as the characters equivalent to c and [.c.] as a collating element, in none of which a ] closes the
    bracket. A class is read by its characters, those past ASCII added for the classes a locale may widen (WIDE_CLASSES); an equivalence or collating
    form, a class bash does not know, and a negated bracket holding any form are read as any character, so that the match is never narrower than
    bash's. ends: the end of each :] =] .] searched for, by the position the
    search started from or -1 when none is left (a failed search is never repeated, so a run of [: costs its length), and the places a scan that found
    no closing ] walked (a later scan that reaches one of them finds none either)."""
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
        if j in dead:                                        # a scan that found no end went on from here: this one would not find one either
            j = n
            break
        walked.append(j)
        if pattern[j] == "[" and pattern[j + 1:j + 2] in (":", "=", "."):
            term = pattern[j + 1] + "]"
            e = ends.get(term)
            if e is None or e[0] > j + 2 or -1 < e[1] < j + 2:  # not searched from here, or found before here: search on
                e = ends[term] = (j + 2, pattern.find(term, j + 2))
            if e[1] >= 0:
                forms = True
                j = e[1] + 2
                continue
        j += 1
    if j >= n:
        dead.update(walked)                                  # each place is walked by one scan that finds no end, so a run of unclosed brackets costs its length
        return r"\[", i                                      # no ] closes it: a plain [
    if not (forms or caret):
        return None                                          # nothing bash reads differently: fnmatch's reading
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
    """The pieces of a glob pattern in order, as glob_translate reads them, in time linear in the pattern: ("*", "*") for a run of stars, ("text", TEXT) for
    literal text, ("one", REGEX) for ? and a bracket (a [ that no ] closes is a plain [). bash: bash's reading of the brackets (bash_bracket)."""
    i, n = 0, len(pattern)
    last = pattern.rfind("]")
    ends = {}                                                # bash_bracket: where each :] =] .] is found after a position (a failed search is not repeated)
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
            read = bash_bracket(pattern, i, ends) if bash or pattern[i + 1:i + 2] == "^" else None   # [^...] negates in every shell: fnmatch's set of ^ is never read
            if read:                                       # [^...], [[:class:]], [[=c=]], [[.c.]]: bash's syntax, which fnmatch does not know
                regex, i = read
                yield "one", regex
            else:
                j = i + 1
                if j < n and pattern[j] == "!":
                    j += 1
                if j < n and pattern[j] == "]":
                    j += 1
                if last < j:                                 # no ] after it closes it: a plain [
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
    """(the regular expression of a glob pattern, as fnmatch.translate writes it; the fewest characters a name it matches has), in time linear in the pattern.
    fnmatch.translate looks for the ] of every [ to the end of the pattern, so a word of brackets that nothing closes (`a[a[a[...`) cost the square of its
    length, and it merges the empty ranges of a class at a cost of the square of the class (glob_class). Here a [ that no ] closes is a plain [ (as for
    fnmatch and the shell), a class is translated by glob_class, a run of * is one *, and the stars are joined as fnmatch joins them (an atomic group for
    each star with the fixed text after it, so no match backtracks). bash: bash's reading of the brackets instead (bash_bracket: [^...], POSIX classes,
    equivalence and collating forms), which glob_matcher matches beside fnmatch's."""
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
    """The match function of a glob pattern for one name, true for a name fnmatch.fnmatchcase matches and for one bash matches (its [^...], POSIX classes,
    equivalence and collating forms: glob_translate with bash; a bracket that starts with ^ is bash's negation in both readings, never fnmatch's set of ^, unless
    a text of the call escaped or quoted what follows a [: glob_readings), or None when no name matches it (it needs more characters than NAME_MAX). Its
    translation costs the length of the pattern (glob_translate), and the budget is read before each pattern is compiled; a pattern is compiled once for
    each reading of a leading ^ or ! (the walk, the protected roots and the records of the run ask about the same ones)."""
    return _glob_matcher(pattern, _QUOTED_LEAD[0])


@functools.lru_cache(maxsize=1024)
def _glob_matcher(pattern, lead):
    """glob_matcher of pattern; lead: a text of the call escaped or quoted what follows a [ (note_quoted_lead), so a leading ^ or ! may be a literal."""
    tick()
    readings = [glob_translate(p, bash) for p, bash in glob_readings(pattern, lead)]
    found = [re.compile(regex).match for regex, least in dict.fromkeys(readings) if least <= NAME_MAX]
    if not found:
        return None
    if len(found) == 1:
        return found[0]
    return lambda name: next((m for m in (f(name) for f in found) if m is not None), None)


def glob_readings(pattern, lead=False):
    """[(pattern, bash)] the guard reads a glob pattern as: fnmatch's reading, bash's (bash_bracket) when a bracket may hold its syntax, and, when a bracket
    that starts with ^ holds a range, that pattern with the hyphens of each such bracket literal (caret_hyphens): the words carry no backslash, so `[^a\\-z]`
    reaches the guard as `[^a-z]`, and the literal reading, which takes out only a, - and z, is the widest of what an escape could have made it. lead: a
    text of the call escaped or quoted what follows a [ (note_quoted_lead), so `[^a]` and `[!a]` may have been `[\\^a]` and `[\\!a]`, the set of ^ (or !)
    and a for bash: then also both readings of the pattern with a backslash before each ^ or ! that follows a [ (`[\\^a]`: fnmatch and bash_bracket read
    a backslash in a bracket as a member, so the leading character is a member too, and the backslash adds a name no less)."""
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


LEAD_MEMBER = re.compile(r"\[([!^])")                       # a ^ or ! that follows a [ (glob_readings: read as a member behind a backslash)


def caret_hyphens(pattern):
    """pattern with every hyphen of each bracket that starts with ^ (and holds no [: [= [. form) moved to the end of the bracket, where it is a literal -."""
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
    """fnmatch.fnmatchcase(name, pattern) for a name of a directory entry (at most NAME_MAX characters), in time linear in the pattern (glob_matcher)."""
    match = glob_matcher(pattern)
    return match is not None and match(name) is not None


def extglob_as_glob(b):
    """b with every extglob pattern replaced by *: a name it could match is then found by the glob, whether or not the line turns extglob on (nested patterns, innermost first)."""
    if "(" not in b:
        return b
    for _ in range(8):
        c = EXTGLOB.sub("*", b)
        if c == b:
            break
        b = c
    return b


def extglob_readings(word):
    """The readings of a word that a command writes or takes away: as written, and, when it holds an extglob pattern, with each one read as * (extglob_as_glob),
    a glob that holds every name the pattern could stand for. bash with extglob on (a line or a shell snapshot can turn it on) matches a name that starts with
    a dot with @(.x), *(.)x and ?(.)x, and the guard's glob matches such names too, so `rm -rf PROJ/@(.x)` is read as `rm -rf PROJ/*`."""
    g = extglob_as_glob(word)
    return (word,) if g == word else (word, g)


def unresolved_directory(b):
    """True when the final component of the word b starts with the key's name prefix and an earlier component holds a variable, a command substitution or a backtick:
    the directory it names is not known (`$X/marshal_x`, `$(cmd)/marshal_x`, `d=$(cmd); $d/marshal_x`), so it could be a credentials directory. Variables the
    environment has were expanded and those the line assigns were replaced before, so what is left is what the guard cannot read. A ) or } in the head with no ( or { before it is the end of
    a substitution or an expansion whose text has spaces (`$(echo DIR)/marshal_x` is cut into the words `$(echo` and `DIR)/marshal_x`)."""
    head, sep, base = b.rpartition("/")
    return bool(sep) and base.startswith(KEY_PREFIXES) and ("$" in head or "`" in head or head.count(")") > head.count("(") or head.count("}") > head.count("{"))


@functools.cache                                     # the files do not change while one command is judged
def key_named(word, here, recursive, assigned=None):
    """The signing key (or, for a recursive reader, a directory holding it) that one shell word stands for, else None. The word
    is read with ~ and variables expanded (the environment's, and the plain assignments the line makes: assigned), braces and globs expanded, symbolic
    links followed; `--opt=path`, `-Opath` and a `<path` redirection are read as their path too. A word with a variable, a substitution or an extglob
    pattern that follows a path in a credentials directory (the path itself may hold a glob) names something the guard cannot tell, and is returned."""
    tick()
    cands = {word, word.lstrip("<"), re.sub(r"^(?:\d+|&)?[<>]+[&|]?", "", word), word.split("=", 1)[-1]}     # 3<key, <key, <>key, <&key
    if word.startswith("-") and not word.startswith("--"):
        cands.add(word[2:])
    for c in list(cands):                                     # NAME=(a b*), NAME+=(...), declare -A NAME=([k]=v): the elements of an array literal are words to glob, as in `for x in WORDS`
        inner = c.strip("()")
        if inner != c:
            cands |= {inner, re.sub(r"^\[[^\]]*\]=", "", inner), inner.rsplit("=", 1)[-1]}
    reads = getattr(assigned, "reads", None) or {}
    if assigned or reads:                                    # d=CRED; cat $d/marshal_x: the word is read as each value the line gives the variable too, also one it makes unknown (Assigned.reads)
        cands |= {v for c in cands for t in (assigned, reads) for v in with_assigned(c, t)}
    unsure = set()                                           # read d; cat $d/marshal_x: a name the line makes unknown is not the environment's, it could name any directory
    if assigned is not None:                                 # $d as $-d, ${d} as ${-d}: a word no environment expands, judged as a variable that is not set
        unsure = {VARIABLE.sub(lambda m: re.sub(r"^\$\{?", r"\g<0>-", m.group(0)) if unknown_name(m, assigned) else m.group(0), c) for c in cands} - cands
        cands |= unsure
    for c in cands:
        if not c or c.startswith("-"):
            continue
        followed = ((with_assigned(c, assigned) != [c] or with_assigned(c, reads) != [c])      # a variable of the line stands in c: the values it gives are candidates themselves, and are judged as the real path
                    and not any(unknown_name(m, assigned) for m in VARIABLE.finditer(c)))      # unless the line makes it unknown too (read d, d=$(cmd), . FILE)
        texts = dict.fromkeys(expand_path(c, lit) for lit in (True, False))     # one text when no value holds a pattern character: its braces count once (MAX_BRACE_WORK)
        readings = dict.fromkeys(b for e in texts for b in brace_expand(e))
        views = private_views(c)
        for b in readings:                                    # each reading of the word (see expand_path): the values as names (MASKED, has_glob and glob_walk see the word's own pattern only) and as the patterns an unquoted expansion makes
            shown = word if c in unsure else views[-1][0](b)  # the word as the member wrote it: a private character of its own stays as written, a name made unknown too
            if not followed and unresolved_directory(b):
                return shown                                  # $X/marshal_x, $(cmd)/marshal_x, DIR/../$X/marshal_x: a name that starts with marshal_ after a directory the guard cannot name
            m = UNREAD.search(b)
            if m:                                            # CRED/${X:-ma}rshal_x, CRED/m$a, CRED/`cmd`x, CRED/@(m)x, or in the directory itself: what it stands for is not known, and a name there could be the key
                head = b[:m.start()].rpartition("/")[0]
                for name, pattern in views:
                    if has_glob(head):                      # cred*/${X:-ma}rshal_x: the directory part is a glob; any directory it matches could be the credentials directory
                        dirs = [real for _, real in glob_walk(pattern(head), here, near_key)]
                    else:
                        dirs = [resolve(here, name(head) + "/" if head or b.startswith("/") else ".")]
                    if any(below_key_dir(x) for x in dirs):
                        return shown
                    kind = next(filter(None, map(below_sealed, dirs)), None)
                    if kind:
                        return kind(shown)                    # QUOTES/$X, research/$X, media/judge/$X: the name it builds could be a quote or the judge salt
            b = extglob_as_glob(b)
            if "${" in b:
                base = os.path.basename(TRIMMED.sub("x", b))      # ${f%%:*}, ${f%/*}, ${f##*/}: the * and the / belong to the pattern, not to the path
                if bool(recursive) or base.startswith(KEY_PREFIXES) or re.search(r"[*?\[]", PARAM_HEAD.sub("${x", base)):   # ${PIPESTATUS[0]} and ${arr[@]+x} are parameters, not globs; a default word after an operator still is one
                    return shown                              # ${X:-dir}/marshal_*: a directory the guard cannot read could be the credentials directory
            plain = re.sub(r"/(?:\./)+", "/", re.sub(r"/{2,}", "/", b)) if "//" in b or "/./" in b else b        # dir//key and dir/./key are the path dir/key
            for name, pattern in views:
                if any(d + os.sep + k in name(plain) for d in key_dirs() for k in KEY_PREFIXES):     # a path inside text, e.g. python -c "open('...')"
                    return shown
                kind = next((k for q, k in sealed_dirs().items() if k.named(name(plain), q)), None)
                if kind:
                    return kind(shown)
                paths = [real for _, real in glob_walk(pattern(b), here, near_key)] if has_glob(b) else []      # every link it matches, and the plain entries near the key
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


KEY_SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "find"}   # these walk down from the path they are given, so only the credentials directory itself reaches the key (one above it, the home directory, is a search of everything else)


def operand_positions(words):
    """The indexes in words of the operands (no option, no redirection and the file it names), as operands() takes them."""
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
    """The indexes in toks of the words that only say where a copy, a move, a link or an extraction PUTS its files (the last operand, -t DIR, tar -C DIR when it extracts):
    a directory above the credentials directory (the home directory) is a place to write to there, and reads nothing."""
    rest = toks[i + 1:]
    out = set()
    if prog in COPIERS or prog in KEY_LINKERS or prog == "cp":
        targeted = False
        for k, t in enumerate(rest):
            m = re.match(r"^-[A-Za-z0-9]*?t(.*)$", t) if prog != "rsync" and t.startswith("-") and not t.startswith("--") else None
            if m or t == "--target-directory" or t.startswith("--target-directory="):
                out.add(i + 1 + k if (m and m.group(1)) or "=" in t else i + 2 + k)       # -tDIR and --target-directory=DIR are one word, -t DIR and -rt DIR two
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
    """The reason a Bash segment reads the lead's signing key, or None: any word of it that names the key, whatever the program, the words before the program
    (`<key cat`, `exec 3<key`) and a segment with no program at all. ls, stat and test only look at a file: their own operands are not read, a redirection
    in front of them is. A recursive reader (cp, rsync, tar, zip ...) also reads a directory that holds the key, but not the one it only writes into
    (`cp src/a.go ~/`); grep and find read it only when the path they walk down from is the credentials directory."""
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
    """True when the real path full lies inside the clone of the nearest run directory `qargi local prepare` made. A
    clone is made from repository content, so a .claude/skills there is the work product (reviewed as a patch), not an
    installed skill. Call it only with a resolved path: a symbolic link in the clone has then already been followed."""
    run = run_dir(os.path.dirname(full)) or run_dir(full)
    return bool(run) and inside(full, os.path.join(os.path.realpath(run), "clone"))


@functools.cache                                     # the files do not change while one command is judged
def protected(full, destructive=False):
    """The protected location a real path belongs to, or None. A destructive command (rm, mv) also reaches a directory
    that holds one, at any depth below it. A project's own skills and agents directories (.claude/skills and .claude/agents for Claude Code; resource_dirs
    has the others) are found by their path components, wherever the project is (below a directory that is taken away, by holds_resource); the repository's `skills/` directory is not
    protected, nor is anything inside the run's clone (see in_clone) unless it resolves into a named root."""
    for r in protected_roots():
        if inside(full, r) or (destructive and inside(r, full)):
            return r
    j = journal_sibling(full)
    if j:
        return j
    if in_clone(full):          # after the named roots: a link in the clone that leads to one was resolved and is denied above
        return None
    parts = full.split(os.sep)
    for comps in resource_dirs()[0]:          # a project's installed skills and member definitions (the latter hold the hook that guards a member)
        n = len(comps)
        if any(tuple(parts[k:k + n]) == comps for k in range(len(parts) - n + 1)):
            return "/".join(comps)
        # a destructive command on a directory above one of them: rm -rf .claude, with .claude/skills in it
        if destructive and any(tuple(parts[-m:]) == comps[:m] and os.path.isdir(os.path.join(full, *comps[m:])) for m in range(1, n)):
            return "/".join(comps)
    return holds_resource(full) if destructive else None   # rm -rf PROJ, mv PROJ /tmp/x: the skills directory of PROJ goes with it


_HOLD = [HOLD_DIRS]                                          # the directories holds_resource may still look into for this call (clear_caches)


def holds_resource(full):
    """The first project's skills or agents directory (resource_dirs, by its components) below the real directory full that is not in a run's clone, else None.
    The walk does not follow a symbolic link (rm, mv and a copy over the directory take the link, not what it leads to) and does not go into the clone of a
    run (its skills are the work product). It looks into HOLD_DIRS directories at most in one call, the directories of every path judged together: past
    that the call is refused (TooDeep), since the directory could hold one past the bound. A directory below it that cannot be read (a mode of 000: the
    walk is not complete) is refused the same way, since it could hold one: a rename takes it along without reading it. One that is gone when the walk
    looks into it (FileNotFoundError: removed since it was listed) holds nothing any more and is skipped; every other error is refused."""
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
            continue                                          # gone since it was listed (a cleanup beside the call): it holds nothing any more
        except OSError as err:
            raise TooDeep("%s: %s" % (d, err.strerror or err), unreadable=True)
    return None


def skill_refusal(call):
    """The reason a call would change a skill (or let an agent skip a plan token), or None."""
    fp = call.path
    if call.kind == "write":
        root = protected(resolve(call.cwd, fp)) if fp else None
        if root:
            return refusal_text(call.name, fp, root)
        return many_names(call.name, fp, os.path.join(call.cwd, os.path.expanduser(fp))) if fp else None     # a second name of a file is that file (hard_linked)
    if call.kind in ("read", "search"):                  # the read tools: the signing key, alone or in a directory the search reaches
        full = resolve(call.cwd, fp) if fp else ""
        kind = full and (is_sealed(full) or (call.kind == "search" and (below_sealed(full) or holds_sealed(full))))
        if kind:
            return kind(fp).refusal(call.name)
        return key_refusal_text(call.name, fp) if full and (is_key(full) or (call.kind == "search" and below_key_dir(full))) else None
    if call.kind != "shell":
        return None
    masked = mask_data(call.command)
    why = bash_skill_refusal(masked, call.cwd, 0)
    if getattr(why, "code", None) == "member-lead-verb":     # a lead verb: read the line once more as text (mask_text), for that verb alone
        text = mask_text(call.command)
        if text not in (call.command, masked) and bash_skill_refusal(masked, call.cwd, 0, verbs=False) is None and bash_skill_refusal(text, call.cwd, 0) is None:
            why = None
    return why or separator_path_refusal(call.command, call.cwd)


SEPARATOR_WORD = re.compile(r"[;|&\n]")
WORD_QUOTING = re.compile(r"[\"'\\]")


def separator_path_refusal(command, here):
    """A backstop of the plain split, which cuts a word at a ; | & or newline even inside quotes and so never judges it whole as a path: a word that,
    after quote removal, still holds one of them and resolves into a protected location, or names the signing key, is refused (`echo x > "s;/x/SKILL.md"`
    or `tee 's;/x/SKILL.md'` with a link `s;` to a skills directory). A read of such a name is refused too: which words a command writes is not read here.
    The directory is the one of the call (a cd in the line is not followed), and a word longer than a path can be is no path."""
    if not WORD_QUOTING.search(command) or not SEPARATOR_WORD.search(command):
        return None
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)   # the redirection operators are words of their own: `x>"a;b"` is x, >, a;b
        lex.whitespace_split, lex.commenters = True, ""
        words = set(lex)
    except ValueError:                                       # an open quote (an apostrophe in a heredoc body): the quoted strings alone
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
    """True when a word assigns, exports or unsets NAME, QARGI_LEAD by default (QARGI_LEAD=x, QARGI_LEAD+=x, -u QARGI_LEAD, -uQARGI_LEAD, --unset=QARGI_LEAD, bare name)."""
    lhs, _, rhs = t.partition("=")
    return lhs.rstrip("+") == name or (lhs in ("--unset", "-u") and rhs == name) or t == "-u" + name


def lead_refusal(toks, i):
    """The reason a segment (its words toks, the program at i) sets or unsets QARGI_LEAD or QARGI_INSTANCE, or None. The names it sets are env_names()'s, as for QARGI_NESTED
    (VAR=x in front, export|declare|... NAME, printf -v NAME and -vNAME, read|mapfile NAME); names_lead() adds the words that unset it (unset NAME, env -u
    NAME) and the operands of the builtins."""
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
    joined = ansi_c(command.replace("\\\n", ""))        # a line continuation joins the lines (segments() does the same, and reads an escaped backslash right)
    if word_then_subst(HANDOFF_SUBST, joined):
        return MarshalReason("qargi marshal handoff with a command substitution in its arguments could be given --write, which writes a file and is not available to an agent; %s"
                             % MARSHAL_NOTE)
    if word_then_subst(PROJECT_SET_SUBST, joined):
        return "qargi project set with a command substitution in its arguments takes a path the guard cannot read, which could be a models answer, and is not available to an agent"
    if word_then_subst(AUDIT_SUBST, joined):
        return "qargi skill accept (packs_audit.py with a command substitution in its arguments could be `store`) changes a skill and is not available to an agent"
    seen, unread_text, frags = set(), None, fragments(command)     # the (text, directory) pairs judged; the refusal of a program text the guard cannot read (program_strings),
                                                         # given when nothing else in the line is refused (a lead verb the line holds is the better reason)
    assigned = join_assignments(outer, line_assignments(command))     # the variables the line sets (and the line that handed it this text)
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
        for at in dirs:                                      # a cd that may not happen leaves several directories: each is judged
            if (seg, at) in seen:                            # judged already
                continue
            seen.add((seg, at))
            if at == UNKNOWN_DIR:
                why = unknown_dir_refusal(toks, i)
                if why:
                    return why
                continue
            joined = xargs_joined(ps, n, toks, i)
            if joined is not None:                           # xargs cut from its replacement or program by a quoted separator: the command read whole as well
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
                    inner += " ; " + " ; ".join(p.text for p in ps[n + 1:n + 201]).replace('"', " ").replace("'", " ")      # a `;` inside the quoted string split it: read the pieces that follow as part of it
                    why = bash_skill_refusal(inner, [at], depth + 1, assigned, verbs)
                    if why:
                        return why
                    for kept in as_programs(shell_string(prog, rest, raw=True))[1:]:   # and with its quotes kept, as the inner shell cuts it
                        why = bash_skill_refusal(kept, [at], depth + 1, assigned, verbs)
                        if why:
                            return why
                why = session_refusal(prog, rest)
                if why:
                    return why
                for text, readable, what in handed_strings(seg) + program_strings(command, seg):   # split --filter, tar --to-command, watch, flock -c, trap, git rebase --exec ...: read as sh -c reads its string
                    if readable is None:                     # a program text that runs or writes what the guard cannot read: refused after the rest of the line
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
                    for t in with_assigned(text, assigned):         # the values the line gives its variables put in; a name it does not give stays a word the rules read as unknown
                        for p in as_programs(t):
                            why = bash_skill_refusal(p, [at], depth + 1, assigned, verbs)
                            if why:
                                return why
                if prog in SHELLS or prog in SOURCES:            # its program on its standard input, or in a file this line writes: read again what the line shows of it
                    fed, unread = program_fed(ps, n, at)
                    if unread or (fed and depth >= 3):
                        return fed_refusal(prog, unread or "a program nested more than three shells deep")
                    if xargs_replace_of(toks, i) == "" and shell_string(prog, rest) is not None:
                        # xargs_replaced puts each input line in place of a replacement it can match exactly; one it cannot read could stand in any word
                        return OwnReason("%s -c behind xargs with a replacement string the guard cannot read (one of -I, -J, -i or --replace with any character but "
                                         "letters, digits, _ @ %% + . , : = ^ and the pair {}, or - first, or set in an option cluster) puts each line of its input into the "
                                         "command line where the guard cannot follow it, and that could make a lead's verb, so it is not available to an agent; "
                                         "use a plain replacement string such as -I{}" % prog)
                    for text in fed + xargs_replaced(ps, n):     # and the -c string behind xargs -I with each item of the input in it
                        for p in as_programs(text):
                            why = bash_skill_refusal(p, [at], depth + 1, assigned, verbs)
                            if why:
                                return why
            elif i >= len(toks) and depth < 3:               # no program: what the words hand on all the same (parallel ::: CMD, cat f | parallel, PAGER=CMD)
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
            if len(readings) > MAX_READINGS:                     # bounded: at most MAX_READINGS other readings of a segment, each at most three deep
                return OwnReason("a command whose wrapper options can be read in more than %d ways (options the guard cannot read, values that read as redirections) "
                                 "is not available to an agent; write the command with fewer of them or in parts" % MAX_READINGS)
            for alt in readings:                                 # a wrapper's option the guard cannot read may take the next word: that reading is judged too
                if depth >= 3:                                   # each such option, like each nested shell, is one reading deeper
                    unread, valued = _parsed(seg)[2:]
                    return OwnReason("the wrapper option %s, %s, is not available to an agent after three such options or nested shells (each such option is read "
                                     "both ways, one reading deeper); write the command with fewer of them or in parts"
                                     % (toks[(unread or valued)[0]], "which the guard cannot read (it may take the next word as its value, which changes what the program is)"
                                        if unread else "whose value the guard cannot read (it reads as a redirection, so the value may be that word or a later one, "
                                        "which changes what the program is)"))
                why = bash_skill_refusal(alt, [at], depth + 1, assigned, verbs)
                if why:
                    return why
            why = protected_write(toks, i, at, assigned) or key_read(toks, i, at, assigned)       # redirections alone, or in front of a program, write and read too
            w = next((k for k in range(min(i, len(toks))) if os.path.basename(toks[k]) in KEY_WHOLE and not assignment(toks[k])), None)
            if not why and w is not None:
                why = key_read(toks, w, at, assigned)            # and with the wrapper as the program: its words read for the key as they were before it was a wrapper
            if why:
                return why
    return unreadable_project_verb(command) or unread_text


def lex(seg):
    """_lex of seg, the text noted for a bracket whose first character may be a literal (note_quoted_lead) on every call, cached or not."""
    note_quoted_lead(seg)
    return _lex(seg)


@functools.cache
def _lex(seg):
    """The words of a command segment as the shell would cut them, each with whether the shell expands it: [(word, bool)]. Quotes are taken off and a
    backslash makes the next character plain; a variable or a substitution expands outside single quotes, a brace or a glob outside any quote."""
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
    """The reason a command runs a `project` verb the guard could not read, or None. The verbs are read from the words of each segment; a quote, a
    substitution, xargs, a brace or a glob can hide which one it is or what it is given. A segment with the word project, one of PROJECT_VERBS after
    it (or a word in the place of the verb that the shell expands), and any expansion in the segment, or xargs in front, is refused whatever it would
    turn out to say. A segment that hands a string to a shell (sh -c, eval) is read again with every quote and backslash taken off, since the string
    is cut into words once more there. This runs after the readable forms were judged (their reasons are the better ones), and does not look at a
    program held in a variable (the limit of the whole guard)."""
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
                    rest = []                                # the first three words after it that are no option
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
    """True when the word t reads as a redirection and holds a blank, or a command separator (; | &), after the redirection's operator (a blank inside the name
    of a named descriptor, {a["x y"]}>f, is bash's own and makes no string): the words carry no quotes, and the shell cuts an unquoted word at a blank and at a
    separator, so t was one quoted word (bash -c "2>/dev/null qargi upgrade", or a separator
    written in ANSI-C quoting, $'2>/dev/null\\x3bPROGRAM'): no redirection, a string that starts with one. A dup such as 2>&1 or >&2 has its & in the operator."""
    m = LEADING_REDIR.match(t)
    return is_redirection(t) and bool(m and re.search(r"[\s;|&]", t[m.end():]))


def shell_string(prog, rest, raw=False):
    """The command text a shell is given to run (sh -c STRING, eval STRING), or None. The quotes left in the string are dropped, which
    is conservative: the text is then read as plain words, and a quote inside a word (pro''ject) joins it as the shell would. A `\\$` or
    `\\`` is read as the expansion it would be for the inner shell (shlex keeps the backslash a double-quoted outer string had before it).
    A word after -c that reads as a redirection and holds a blank (quoted_string) was one quoted word: it is read as the string too, beside the
    reading where it is a redirection the shell takes out (each reading is a command of the text). raw: the text with its quotes left in
    (as_programs reads it both ways)."""
    if prog == "eval":
        text = " ".join(rest)
    elif prog in SHELLS:
        c = next((k for k, t in enumerate(rest) if SHELL_C.match(re.split(r"[<>]", t)[0])), None)   # -c, or -c>/dev/null (read_options: not readable)
        if c is None:
            return None
        k, ends, readable, _ = read_options(prog, rest)
        if readable and "c" in ends:                         # the string is the first word past the options, not the word after -c (bash -c -e STRING, -co errexit STRING)
            text = " ; ".join([t for t in rest[c + 1:k] if quoted_string(t)] + [" ".join(rest[k:])])   # the last part is empty when no word follows: the string is in the pieces that follow (bash -c$(true) STRING)
        elif readable:
            text = " ".join(rest[c + 1:])
        else:                                                # options the guard cannot read: any word after -c may be the string, so each is read as a command
            text = " ; ".join(t for t in rest[c + 1:] if not is_redirection(t) or quoted_string(t))
    else:
        return None
    return text if raw else as_program(text)


STRING_OPTIONS = {                                           # program: (short options, long options) whose value is a command line a shell runs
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
JOINERS = {"watch", "parallel", "sem"}                       # wrappers that join the words after their options into a command line a shell runs (watch without -x)
STRING_ENV = {"PAGER", "EDITOR", "VISUAL", "MANPAGER", "LESSOPEN", "LESSCLOSE", "BROWSER", "GIT_PAGER", "GIT_EDITOR", "GIT_SSH_COMMAND",
              "PROMPT_COMMAND"}   # an assignment in front of a program, or exported: a command line it, or a program it starts, may run (git, man, less, bash -i)
SOURCED_ENV = {"BASH_ENV", "ENV"}                            # the name of a file a shell sources when it starts, expanded first ($(..) in it runs): read as `. VALUE`
ASSIGNERS = {"export", "declare", "typeset", "readonly", "local"}   # builtins whose NAME=VALUE words assign (export NAME=VALUE hands VALUE to every later program)
TAR_VALUE_LETTERS = "bCfFgHIKLNTVX"                          # GNU tar's short options that take a value: in the old-style first word (tar xIf PROG FILE) each takes the next word
PARALLEL_SOURCES = re.compile(r"^::::?\+?$")                 # :::, :::+ (values on the line), ::::, ::::+ (files of values)
PARALLEL_REPLACE = re.compile(r"\{\d*(?:\.|/|//|/\.|#|%)?\}|\{\d*=.*?=\}", re.S)   # parallel's replacement strings: {}, {.}, {/}, {//}, {/.}, {#}, {%}, {N...}, {=perl=}
PARALLEL_OWN_STRINGS = {"--plus", "--rpl", "--er", "--extensionreplace", "--bnr", "--basenamereplace", "--dnr", "--dirnamereplace", "--bner",
                        "--basenameextensionreplace", "--sr", "--seqreplace", "--slotreplace", "--tagstring"}   # options that define or rename a replacement string
PARALLEL_INPUT = "$PARALLEL_INPUT"                            # the value of a source the line does not show (parallel's input, a file): a variable the line does not give
MAX_PARALLEL = 256                                            # the readings of parallel's values judged one by one, at most; more is refused (TooManyItems)
MAX_XARGS = 200                                               # the lines of xargs -I's input put into a shell's -c string one by one, at most; more is refused
PARALLEL_EDITS = {"": lambda v: v, ".": lambda v: os.path.splitext(v)[0], "/": os.path.basename, "//": os.path.dirname,
                  "/.": lambda v: os.path.splitext(os.path.basename(v))[0], "#": lambda v: "1", "%": lambda v: "1"}   # what {}, {.}, {/}, {//}, {/.}, {#}, {%} make of a value
TERMINALS = {"tmux", "screen", "dtach", "abduco", "byobu", "zellij"}   # run a command in a terminal session, or type into one, where the guard never reads it
TMUX_READ = {"ls", "list-sessions", "list-windows", "lsw", "list-panes", "lsp", "list-clients", "lsc", "list-buffers", "lsb", "list-commands", "lscm", "list-keys",
             "lsk", "has-session", "has", "display-message", "display", "capture-pane", "capturep", "show-options", "show", "show-environment", "showenv",
             "show-messages", "showmsgs", "info", "server-info", "-V"}
SCHEDULERS = {"at", "batch", "crontab"}                        # run a command later, read from their input or a file: the guard never reads it
EDITORS = {"vi", "vim", "nvim", "ex", "view", "vimdiff", "gvim", "rvim", "evim"}   # -c CMD, --cmd CMD, +CMD, -S FILE, -s FILE run editor commands, and an editor command can run a shell


def option_strings(words, shorts, longs):
    """[(value, expands)] of the options in words (lex words: (text, whether the shell expands it)) whose value is a command line: a long one as --name=V,
    --name V or an abbreviation of it (GNU getopt), a short one at the end of a cluster with V the next word (-qc V) or glued to it (-cV)."""
    out, k = [], 0
    while k < len(words):
        t, x = words[k]
        k += 1
        if t == "--":
            break
        if t.startswith("--") and len(t) > 2:
            name, eq, value = t.partition("=")
            if any(o == name or (len(name) > 2 and o.startswith(name)) for o in longs):   # getopt_long takes any unique prefix (--f is split's --filter); an ambiguous one runs nothing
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
    """The glob of the name split gives FILE for its --filter command: the files it would write without the filter (split_targets), PREFIX*."""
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
    """The command lines GNU parallel runs for the template (its words joined) with its options between and the words after it (:::, :::+ VALUES; ::::,
    ::::+ FILES): each combination of the values of the sources put in the replacement strings ({}, {.}, {1} ...; -I REPL; a {=perl=} string is a
    value the line does not show), or after the template when it has none. A source the line does not show (its input when no source is given, -a
    FILE, :::: FILE) is read as PARALLEL_INPUT, a variable the line does not give: it stands for any value. More than MAX_PARALLEL combinations are
    refused (TooManyItems): the ones past a cut would run unread.
    --pipe and --pipepart give the input to the command's standard input and put no value in the line. With no template each value is the command.
    Returns (the command lines, the reason or None): a value the line does not show where it is the program (no template, a replacement string as the
    program, or in the string of a shell, eval or an interpreter's program: parallel_input_program) cannot be read, and neither can the replacement strings
    --plus, --rpl and the options that rename one define (PARALLEL_OWN_STRINGS). -I REPL, -IREPL, -i and --replace[=REPL] give REPL ({} without one).
    template_words: the words of the template as the shell cut them (template joins them), which tell where a value stands."""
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
    for text in out if unread else ():                      # a value the guard does not see, where it is the command
        if parallel_input_program(text, template, template_words, repl, quoted, between):
            return out, "parallel runs a command its input or a file gives (%s), which the guard does not see" % text.strip()
    return out, None


PARALLEL_PLAIN = re.compile(r"[\w./,:=+@%~-]*")              # a word a shell cuts at its blanks alone: parallel_input_program reads such a template by its blanks


def parallel_input_program(text, template, template_words, repl, quoted, between):
    """True when a value the line does not show (PARALLEL_INPUT) can be the command of the line text that parallel runs for the template: no program, the
    program word, a word before it (a wrapper's option, an assignment), anything of a shell's or eval's line, and for an interpreter (interpreter_of) a word
    where it reads its options or its program: before a `--` that ends its options, the program text after that `--` (awk's and sed's first operand when
    no -e or -f gave one), and for perl, ruby and python with no -e or -c program the script after it. A value after such a `--`, behind a program and a
    script written out (`parallel sed -n 1p -- {} :::: list`), is a file name, and is allowed. Where the value stands is read from the template's words
    (template_words), each value one word: with -q (quoted) parallel hands them on as they are, else a shell cuts their joined text again, which is read
    by its blanks only when every word is plain (PARALLEL_PLAIN: no quote, backslash, $, separator or glob a shell would read). Otherwise, with a
    {=perl=} string, which may span words, when the words are not known (template_words None: the segment was cut inside a quoted string), and when a word
    before the template that parallel's options were read from is a wrapper, an assignment or holds a replacement string (`parallel env X={} perl ...`:
    it may be part of the command), any value in an interpreter's line is refused, as it is in a shell's."""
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

    def plain_of(w):                                         # the word without its replacement strings (each a quoted value)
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
    """[(text, readable, what)]: the command lines the segment hands a shell beside sh -c and eval (shell_string): the values of STRING_OPTIONS of a wrapper
    or of the program (tar's I and F in its old-style first word too), git rebase --exec, difftool --extcmd, filter-branch --*-filter, submodule foreach and
    bisect run, trap's command, make's SHELL=, socat's EXEC: and SYSTEM: addresses, PAGER, EDITOR, BROWSER (each :-separated command), GIT_PAGER and the like
    (STRING_ENV) assigned in front of a program, alone or by export and the other ASSIGNERS, BASH_ENV and ENV (SOURCED_ENV) as `. VALUE`, the value of an
    alias, less +!CMD and +|MCMD, the words after a joining wrapper (JOINERS: watch without -x, parallel and sem up to :::; parallel's also with the values
    of its sources put in, parallel_readings) and a program word with a blank in it (sudo -s 'CMD', parallel 'CMD'), and the string of sh -c and eval
    when the outer shell expands it. readable is False when a command substitution the outer shell runs builds the text: what it holds cannot be read. A
    variable is no such case: the callers put in the values the line gives it (with_assigned), and a name it does not give stays a word the rules read as
    unknown, as in any command. The words are the shell's (lex), the program is found past assignments and wrappers (skip_wrappers)."""
    words = list(lex(seg))
    names = [w for w, _ in words]
    if not names:
        return []
    i = skip_wrappers(list(names))[0]
    out = []

    def add(text, x, what):
        readable = not (x and ("$(" in text or "`" in text))     # a substitution the outer shell runs builds it; a variable is put in or stays an unknown word
        out.append((text, readable, what))
    for k in range(min(i + 1, len(names))):
        name = os.path.basename(names[k])
        rest = words[k + 1:]
        if k < i and not (name == "runuser" and not any(t in ("-u", "--user") or t.startswith("--user=") for t in names[k + 1:i])):
            rest = words[k + 1:i + 1]                            # a wrapper's own words end at its program (flock f cc -c X: the -c is cc's); the program word stays, the
                                                                  # string of flock -c that skip_wrappers takes for the program (runuser USER -c CMD has no program: all of it)
        if name in STRING_OPTIONS:
            for v, x in option_strings(rest, *STRING_OPTIONS[name]):
                if name == "split":                               # split sets FILE to the name the piece would have had: PREFIX and a suffix
                    v = re.sub(r"\$(?:\{FILE\}|FILE\b)", split_file(rest), v)
                add(v, x, "%s option" % name)
            if name in ("tar", "gtar", "bsdtar"):                # --checkpoint-action=exec=CMD (dot, echo, bell, ttyout=... run nothing)
                for v, x in option_strings(rest, (), ("--checkpoint-action",)):
                    if v.startswith("exec="):
                        add(v[5:], x, "tar --checkpoint-action")
                if rest and re.fullmatch(r"[A-Za-z]+", rest[0][0]):   # the old-style first word (tar xIf PROG FILE): each letter that takes a value takes the next word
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
                if name == "parallel":                       # with its values put in; with no template each value is the command
                    try:
                        whole = bool(split_words(seg))           # an unbalanced quote: the segment was cut inside a quoted string, and the words are not all here
                    except ValueError:
                        whole = False
                    readings, why = parallel_readings(text, between, [t for t, _ in after], [t for t, _ in tail] if whole else None)
                    if why:
                        out.append((why, None, name))
                    for v in readings:
                        add(v, x, name)
    if i < len(names) and re.search(r"\s", names[i]):
        add(" ".join(names[i:]), any(x for _, x in words[i:]), "a program word with a blank")
    given = words[:i] + (words[i + 1:] if i < len(names) and os.path.basename(names[i]) in ASSIGNERS else [])   # VAR=x in front, export|declare ... VAR=x
    for t, x in given:
        m = ASSIGNMENT.match(t)
        if m and m.group(1) in STRING_ENV:
            for part in t[m.end():].split(":") if m.group(1) == "BROWSER" else [t[m.end():]]:    # BROWSER: commands to try in turn, :-separated
                add(part, x, m.group(1))
        elif m and m.group(1) in SOURCED_ENV:
            add(". " + t[m.end():], x, m.group(1))
    if i >= len(names):
        return out
    prog, rest = os.path.basename(names[i]), words[i + 1:]
    if prog == "alias":                                      # alias NAME=VALUE: VALUE runs where NAME is used
        for t, x in rest:
            if "=" in t and not t.startswith("-"):
                add(t.split("=", 1)[1], x, "alias")
    elif prog == "less":                                     # less +!CMD runs CMD in a shell, +|MCMD pipes to CMD (M: a mark); ++CMD is +CMD for every file
        for t, x in rest:
            if t == "--":
                break
            c = t.lstrip("+") if t.startswith("+") else ""
            if c.startswith("!"):
                add(c[1:], x, "less +!")
            elif c.startswith("|") and len(c) > 2:
                add(c[2:], x, "less +|")
    if prog in SHELLS or prog == "eval":                     # sh -c STRING and eval are read by shell_string; here a string the outer shell expands, read with the values the line gives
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
    """The reason a terminal session (TERMINALS), a scheduler (SCHEDULERS) or an editor given commands (EDITORS) is refused, or None: what it runs is typed
    into a terminal, run later or written in the editor's own language, and the guard reads none of it. tmux may list and show (TMUX_READ), screen list its
    sessions (-ls), crontab list the table (-l), at list or remove jobs (-l, -r, -d)."""
    if prog == "tmux":
        k = 0
        while k < len(rest) and rest[k].startswith("-") and rest[k] not in ("-V",):
            if rest[k] == "-c":
                break                                            # tmux -c CMD runs CMD with the shell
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
    """A program text a shell is handed, made ready to be read again as shell_string reads one (its quotes dropped, `\\$` and `\\`` as the expansions)."""
    return text.replace('"', "").replace("'", "").replace("\\$", "$").replace("\\`", "`")


def as_programs(text):
    """The readings of a program text a shell is handed: as_program, and the text with its quotes kept when it holds one, as the inner shell reads it (its
    cut as the shell cuts it, passes, then keeps a quoted separator in its word: `sh -c "env 'X=a;b' git push"`)."""
    plain, kept = as_program(text), text.replace("\\$", "$").replace("\\`", "`")
    return [plain] if kept == plain else [plain, kept]


def handed_unread(command, depth=0):
    """The first construct that the guard does not model (shell_unread) in a command line that a command of the line hands a shell (sh -c STRING, eval, the
    strings handed_strings and program_strings find), with its quotes kept, three shells deep; or None. Only the commands of the cut as the shell cuts it
    (shell_passes) are asked: the plain cut also makes pieces out of words, whose strings no shell is handed."""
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
PROGRAM_OPTS = {                                              # per language: (the letters that take a value, stuck to them or in the next word; the letters whose value
    "perl": ("IMm", "xidDFV"),                                # is only ever stuck to them)
    "ruby": ("ICrEF", "xiK"),
    "python": ("WX", ""),
    "awk": ("fvFilEW", "odpDLM"),
    "sed": ("lf", "i"),
}
PROGRAM_OPTIONAL = {"perl": {"l": r"[0-7]*", "0": r"(?:x[0-9A-Fa-f]*|[0-7]*)", "C": r"(?:\d+|[IOESioDALa]*)"},   # letters whose value is optional, stuck
                    "ruby": {"0": r"[0-7]*", "W": r"(?:\d+|:[\w-]+)?", "T": r"\d*"}}                          # to them: the pattern of what they take
PROGRAM_LONGS = {"awk": ("--source", "--file", "--assign", "--field-separator", "--include", "--load", "--exec"), "sed": ("--expression", "--file", "--line-length"),
                 "ruby": ("--encoding",), "perl": (), "python": ("--check-hash-based-pycs",)}   # the long options that take the next word when no = gives the value
PROGRAM_SPECIAL = re.compile(r"[\s;|&<>()$`\"'\\]")           # what a path a program writes cannot hold and be one plain word of a shell line


def interpreter_of(prog):
    """The language of the program word prog whose program text the guard reads: "perl", "ruby", "python", "awk", "sed", or None."""
    for lang, pattern in (("perl", r"perl[0-9.]*"), ("ruby", r"ruby[0-9.]*"), ("python", r"python[0-9.]*")):
        if re.fullmatch(pattern, prog):
            return lang
    return "awk" if prog in AWKS else "sed" if prog in SEDS else None


def program_words(lang, words):
    """[(text, expands)] of the program texts an interpreter of the language lang is given among its words (lex words, its redirections taken out): perl's
    -e and -E and ruby's -e, each of them, the value stuck to the letter or the next word, in a cluster such as -ne too; python's -c; awk's -e and
    --source texts, and its program, the first word that is no option, unless -f, -E or --file gives a program file; sed's -e and --expression scripts, or
    its first word that is no option unless -f gives the script. Empty when the program is a file. The value of an option that takes one is passed over
    (PROGRAM_OPTS, PROGRAM_LONGS: perl -I DIR, awk -v NAME=VALUE, sed -l N); an option the tables do not know is read as taking none."""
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
                if optional:                                  # perl -l, -0, -C, ruby -0, -W, -T: a value only when one follows, and the cluster goes on
                    j += re.match(optional, rest).end()
                    continue
                if (c == "e" and lang != "python") or (c == "E" and lang == "perl") or (c == "c" and lang == "python"):
                    if rest:
                        out.append((rest, x))
                    elif k < len(words):
                        out.append(words[k])
                        k += 1
                    if lang == "python":
                        return out                            # python -c CMD: the words after it are the program's arguments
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
            return out                                       # the first word that is no option: the program's file, or the first argument of a -e program
        if first is None and not files and not out:
            first = (t, x)
            out.append(first)
    if files and first is not None:
        out.remove(first)                                    # awk -f FILE, sed -f FILE: the first word was a file to read, not the program
    return out


class Unread(Exception):
    """A program text that runs a command or writes a file the guard cannot read: the reason, for the refusal."""


@functools.cache
def program_effects(lang, text):
    """(command lines, reason or None) of a program text of the language lang: the shell command lines that stand for what it runs and writes, a command as
    the program gives it to the shell, and for a file `: >> PATH` (written in place), `rm -rf -- PATH`, `mkdir -p -- PATH`, `mv|cp -r|ln|ln -s -- A B`
    (as_effect), judged as a string handed to a shell is; and, when the program runs or writes something whose command or path is no literal the guard
    can read (a variable, an interpolated or joined string, code built while it runs), the reason. A program that runs and writes nothing gives
    ([], None): the guard reads its literal calls, it does not run it (a barrier, not a sandbox)."""
    try:
        if lang == "sed":
            return sed_effects(text), None
        if lang == "awk":
            return awk_effects(text), None
        return code_effects(lang, text)
    except Unread as e:
        return [], str(e)


def fed(lang, cmd):
    """The shell line of a command whose standard input a program of the language lang writes: CMD fed by that program's output, which the guard does
    not read (program_fed refuses a shell there, as it refuses `echo TEXT | sh` for what it cannot read; `sort` there is only a command)."""
    return "%s | %s" % (lang, cmd)


def shell_word(path):
    """A path as one plain word of a shell line; Unread when it is empty or holds what a shell reads otherwise (a blank, a quote, a separator, $, a backtick)."""
    if not path or PROGRAM_SPECIAL.search(path):
        raise Unread("a path the guard cannot carry as one word (%r)" % path[:80])
    return path


def as_effect(kind, paths):
    """The shell command lines of an effect of kind (write, remove, make; move, copy, link, symlink from the first path to the second) on literal paths."""
    p = [shell_word(x) for x in paths]
    if kind == "write":
        return [": >> " + x for x in p]
    if kind == "remove":
        return ["rm -rf -- " + x for x in p]
    if kind == "make":
        return ["mkdir -p -- " + x for x in p]
    return ["%s -- %s %s" % ({"move": "mv", "copy": "cp -r", "link": "ln", "symlink": "ln -s"}[kind], p[0], p[1])]


def sed_effects(script):
    """The effects of a sed script (program_effects), read command by command as GNU sed reads it: e COMMAND runs COMMAND, w FILE and W FILE and the w
    flag of s write FILE; e without a command and the e flag of s run the pattern space, which cannot be read. A script that does not parse cannot be read.
    A regular expression (an address, the pattern of s) ends at its delimiter outside a bracket expression: `/[/]/p` is the address [/] (sed_bracket)."""
    out, k, n, depth = [], 0, len(script), 0
    bad = "a sed script the guard cannot read"
    unfound = {}                                             # where sed_bracket found no end of a [: [= [. form up to, and the end of the line (a search is not repeated)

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
        while k < n and script[k] in " \t":                    # GNU sed takes blanks around the comma of a range (1 , 3p, /a/, /b/p)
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
            while line.endswith("\\") and k < n:              # a backslash at the end of the line goes on to the next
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
    """The index past the bracket expression that opens at script[k] in a regular expression of a sed script, as GNU sed reads it: a ] right after the [ (or
    after [^) is a member, so is a backslash, and the ] of a [:class:], [=c=] or [.c.] form closes no bracket. A bracket that a newline or the end of the
    script comes before its ] leaves the index there, so the regular expression is not ended. Unread when a form is in the bracket and the delimiter d
    or a [ stands between the first ] after the opening and the ] that closes it: a sed that does not know the forms (busybox's) ends the bracket at that
    first ] and would read the rest of the script otherwise. unfound: the end of the line the bracket is on ("nl"), and for each :] =] .] the end of a line
    it is not on (a form's end is looked for up to the end of its line, and a failed search is not repeated on that line), so a run of forms costs its
    length."""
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
AWK_REGEX_AFTER = {"print", "printf", "return", "in", "getline", "if", "while", "for", "do", "else"}   # words after which a / starts a regular expression


def awk_tokens(text):
    """[(kind, value)] of an awk program: "nl", "str" (its value), "id", "num", "re" (a regular expression), "op". A / starts a regular expression where an
    operand cannot stand before it (at the start, after an operator other than ) or ], or after one of AWK_REGEX_AFTER)."""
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
            j, cls = k, False                                  # a regular expression: to the / that no backslash escapes and no bracket holds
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
    """The effects of an awk program (program_effects): system(CMD), print|printf ... | CMD (and |&), CMD | getline run CMD; print|printf ... > FILE and
    >> FILE write FILE. A command or a file that is no single string literal cannot be read."""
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
            printing = depth                                   # the depth of the brackets the statement started at: a > or | there is a redirection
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
        elif kind == "op" and v in ("|", "|&") and (printing is None or depth != printing):    # CMD | getline: the command stands before the pipe
            if k == 0 or toks[k + 1:k + 2] != [("id", "getline")]:
                raise Unread("an awk pipe the guard cannot read")
            out.append(literal(toks[k - 1:k], "| getline"))
        elif kind == "op" and v in ("|", "|&", ">", ">>") and printing is not None and depth == printing:
            j = k + 1                                          # print ... | CMD, print ... > FILE: the expression after it, to the end of the statement
            while j < len(toks) and toks[j][0] != "nl" and toks[j] not in (("op", ";"), ("op", "}")):
                j += 1
            value = literal(toks[k + 1:j], "print %s" % v)
            out += [fed("awk", value)] if v in ("|", "|&") else as_effect("write", [value])
            k = j
            continue
        k += 1
    return out


class TokenFail(Exception):
    """A perl, ruby or python program that code_tokens cannot cut (a quote or a regular expression not closed, a heredoc): code_effects reads its words."""


PERL_QUOTES = {"q", "qq", "qw", "qx", "m", "qr", "s", "tr", "y"}
PAIRS = {"(": ")", "[": "]", "{": "}", "<": ">"}
CODE_REGEX_AFTER = {"split", "grep", "map", "if", "unless", "and", "or", "not", "return", "while", "until", "when", "print", "push", "unshift", "x", "join",
                    "elsif", "puts", "scan", "gsub", "sub", "match", "case"}   # words after which a / starts a regular expression (perl, ruby)
CODE_OPS = ("**=", "...", "<=>", "||=", "&&=", "//=", "<<=", ">>=", "=>", "->", "::", "&&", "||", "//", "==", "!=", "<=", ">=", "=~", "!~", "..", "**", "++", "--",
            "+=", "-=", "*=", "/=", ".=", "%=", "<<", ">>", "|=", "&=", "^=")
PERL_VAR = re.compile(r"[$@%]#?(?:\{[^}]*\}|(?:::)?\w+(?:::\w+)*|\^\w|\W)")
RUBY_VAR = re.compile(r"(?:\$(?:\w+|\W)|@@?\w+)")


def delimited_text(text, k, close, open_=None):
    """(the text from k to the close no backslash escapes, the index past it); brackets nest when open_ is given. TokenFail when nothing closes it."""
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
    """True when the body of a double-quoted string takes a value from the program (perl's $x and @x, ruby's #{..}, #@x and #$x, a python f-string's {..})."""
    if lang == "perl":
        return bool(re.search(r"(?<!\\)(?:\\\\)*[$@](?=[\w{:$^!/\\])", body))
    if lang == "ruby":
        return bool(re.search(r"(?<!\\)(?:\\\\)*#[{@$]", body))
    return bool(re.search(r"\{(?!\{)", body))


def unescaped(body):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "0": "\0"}.get(m.group(1), m.group(1)), body, flags=re.S)


def code_tokens(lang, text):
    """[(kind, value)] of a perl, ruby or python program: "id" (a name; perl's with ::), "var" (a perl or ruby variable), "str" (a string the program gives
    as written: its value), "istr" (one that takes a value from the program), "list" (qw(..), %w(..): its words), "cmd" and "icmd" (a backtick, qx or %x
    command, as written or taking a value), "num", "re", "subst" (perl's s///: its flags and replacement), "op" (a newline is one in ruby and python, where
    it ends a statement). Comments are dropped. TokenFail when the text cannot be cut (a quote or a regular expression not closed, a heredoc)."""
    out, k, n = [], 0, len(text)

    def operand():
        if not out:
            return False
        kind, v = out[-1]
        return v in (")", "]", "}") if kind == "op" else not (kind == "id" and v in CODE_REGEX_AFTER)

    def string(k, prefix=""):
        """The string that starts at k (python: after its prefix): (token, the index past it)."""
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
            raise TokenFail()                                  # a heredoc
        else:
            op = next((o for o in CODE_OPS if text.startswith(o, k)), c)
            out.append(("op", op))
            k += len(op)
    return out


# What a call does: ("run",) runs its command; ("open", HOW) opens a file or a pipe; (EFFECT, "first"|"all"|"two") changes the path that is its first argument,
# every path among its arguments, or from its first to its second (EFFECT: write, remove, make, move, copy, link, symlink, as as_effect); ("unread",) runs or
# writes in a way the guard does not read.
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
PYTHON_RUNS = ("os.exec", "os.spawn", "os.posix_spawn")     # every function of these names runs a command
SUBPROCESS_RUNS = {"run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput"}
PYTHON_PATH_METHODS = {"write_text": "write", "write_bytes": "write", "touch": "write", "chmod": "write", "unlink": "remove", "rmdir": "remove", "mkdir": "make",
                       "rename": "move", "symlink_to": "symlink", "hardlink_to": "link", "open": "open", "extractall": "unread", "extract": "unread"}   # .METHOD(..) of a path
DYNAMIC = {"perl": {"syscall"},
           "ruby": {"eval", "instance_eval", "class_eval", "module_eval", "instance_exec", "class_exec", "send", "public_send", "__send__", "method",
                    "define_method", "const_get", "binding", "ObjectSpace"},
           "python": {"exec", "eval", "compile", "__import__", "getattr", "globals", "vars", "__builtins__"}}
PYTHON_DYNAMIC_MODULES = ("importlib.", "ctypes.", "runpy.")    # every call of these runs code the program builds or loads (but PYTHON_READ_MODULES)
PYTHON_READ_MODULES = ("importlib.metadata.", "importlib.resources.")    # what a package declares, its data: read, nothing run
PYTHON_DYNAMIC_CALLS = {"pickle.load", "pickle.loads", "marshal.load", "marshal.loads", "ctypes", "importlib", "runpy"}   # load code from data
SUBPROCESS_KWARGS = {"shell", "check", "text", "capture_output", "universal_newlines", "stdout", "stderr", "stdin", "timeout", "encoding", "errors", "bufsize",
                     "close_fds", "input", "start_new_session"}   # the keywords of a subprocess call that change neither the command nor where it runs (cwd= does)
STATEMENT_END = {"or", "and", "if", "unless", "while", "until", "do", "foreach", "for"}   # perl and ruby: the words that end the arguments of a call without ( )


def code_effects(lang, text):
    """The effects of a perl, ruby or python program (program_effects), its calls read with their arguments (CodeReader). A program that cannot be cut into
    tokens cannot be read when a name of a call that runs or writes, or a backtick, is among its words; with none it runs and writes nothing."""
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
    """The calls of a tokenized perl, ruby or python program read with their arguments (code_effects): what each runs and writes, as shell lines."""

    def __init__(self, lang, toks):
        self.lang, self.toks, self.out, self.alias, self.star, self.why = lang, toks, [], {}, set(), None
        if lang == "python":
            self.imports()

    def imports(self):
        """python's import X [as Y] and from X import A [as B] (or *): what each local name stands for (alias), and the modules imported whole (star)."""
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
        """(the dotted name of the call whose first word is at k, the index past it): ruby's :: and python's . joined; python's through its imports."""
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
        """(the arguments of a call whose name ends before j, each a list of tokens, the index past them), or (None, j) for a python name that is not called.
        With ( they are what it holds; perl and ruby take them without one too, to the end of the statement (;, a ruby newline, an unmatched bracket, ||,
        &&, ?, or a word of STATEMENT_END)."""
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
        """What an argument is: ("str", V); ("num",) for a number (or undef, None, nil); ("list", [V..]) for a list of strings; ("kw", NAME, VALUE) for python's
        NAME=VALUE or ruby's NAME: VALUE; ("other",) for anything else (a variable, an expression, a call)."""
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
        """(the shell lines of what the program runs and writes, the first reason it cannot be read or None). Every call is read, those among the
        arguments of another too (subprocess.run(.., stdout=open(F, "w")) writes F), also after a call that cannot be read."""
        k = 0
        while k < len(self.toks):
            try:
                k = self.step(k)
            except Unread as e:
                self.why = self.why or str(e)
                k += 1
        return self.out, self.why

    def step(self, k):
        """Read the token at k; the index of the next one to read."""
        t, lang = self.toks, self.lang
        tick()
        kind, v = t[k]
        prev = t[k - 1] if k else ("op", ";")
        nxt = t[k + 1] if k + 1 < len(t) else ("op", ";")
        if lang == "python" and (kind, v) in (("id", "import"), ("id", "from")) and prev[0] == "op" and prev[1] in (";", "\n", ":"):
            while k < len(t) and t[k] not in (("op", ";"), ("op", "\n")):
                k += 1                                    # an import names, it calls nothing (imports() reads it)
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
            return k + 2                                  # and on into its arguments
        elif kind == "id":
            if v in DYNAMIC[lang] and (lang == "ruby" or prev != ("op", ".")) or lang == "perl" and v == "eval" and nxt != ("op", "{"):
                raise Unread("%s's %s runs code the program builds" % (lang, v))
            if lang == "python" and prev != ("op", "."):
                dotted = self.name_at(k)[0]
                if dotted in PYTHON_DYNAMIC_CALLS or dotted.startswith(PYTHON_DYNAMIC_MODULES) and not dotted.startswith(PYTHON_READ_MODULES):
                    raise Unread("python's %s runs code the program builds or loads" % dotted)
            if prev in (("op", "."), ("op", "->"), ("op", "::")) or (lang != "python" and nxt in (("op", "=>"), ("op", ":"))) or (prev == ("op", "{") and nxt == ("op", "}")):
                return k + 1                              # a method of another object (x.open), a hash key (open => 1, open: 1, $h{open})
            name, j = self.name_at(k)
            what = self.kind_of(name)
            if what:
                args, _ = self.arguments(j)
                if args is None:
                    raise Unread("python's %s named and not called, which the guard does not follow" % name)
                self.call(name, what, args)
                return j                                  # and on into its arguments, where another call may be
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
        """True when the call writes into the standard input of the command it runs: python's os.popen(CMD, "w"), subprocess with input= or a stdin= other
        than DEVNULL or None, ruby's IO.popen(CMD, "w"|"r+"|"w+"), Open3's popen functions and capture with stdin_data:."""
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
        if feeding:                                           # the command reads what the program writes into it
            cmds = []
            saved, self.out = self.out, cmds
            try:
                self.run(name, pos[:1] if self.lang == "python" and name == "os.popen" or self.lang == "ruby" and name == "IO.popen" else pos, kws)
            finally:
                self.out = saved
            self.out += [fed(self.lang, c) for c in cmds]
            return None
        if self.lang == "python" and name.startswith(PYTHON_RUNS):    # os.execvp(FILE, ARGS), os.execl(PATH, ARG0, ARG1 ...): the arguments are the command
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
        if how == "perl":                                     # open FH, SPEC; open FH, MODE, PATH [, LIST]
            spec = pos[1:]
            if not spec or spec[0][0] != "str":
                raise Unread("perl's open with a mode or a file the guard cannot read")
            mode = spec[0][1].strip()
            if len(spec) == 1:                                # two arguments: the mode is in the text, before the name (or a | before or after a command)
                if mode.startswith("|") or mode.endswith("|"):
                    cmd = mode.strip("|").strip()
                    if cmd in ("", "-"):
                        raise Unread("perl's open of a fork, which the guard does not read")
                    return self.out.append(fed("perl", cmd) if mode.startswith("|") else cmd)   # |CMD: the program writes into CMD
                m = re.match(r"^(\+?>>?|\+<)\s*(.*)$", mode)
                if m and not m.group(2).startswith("&"):
                    self.out += as_effect("write", [m.group(2).strip()])
                return
            if "|" in mode:
                rest = spec[1:]
                if all(a[0] == "str" for a in rest):
                    cmd = rest[0][1] if len(rest) == 1 else shlex.join(a[1] for a in rest)
                    return self.out.append(fed("perl", cmd) if mode.startswith("|") else cmd)          # |-: the program writes into CMD
                raise Unread("perl's open of a pipe to a command the guard cannot read")
            if re.match(r"^(\+?>|\+<)", mode) and "&" not in mode:
                if spec[1][0] != "str":
                    raise Unread("perl's open for writing of a path the guard cannot read")
                self.out += as_effect("write", [spec[1][1]])
            return
        if how == "os":                                       # os.open(PATH, FLAGS): written with O_WRONLY, O_RDWR, O_CREAT, O_TRUNC or O_APPEND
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
        """pathlib.Path(LITERAL).METHOD(..) at the . at k (PYTHON_PATH_METHODS): what the method does to the path; on any other receiver the path cannot be
        read, but for .open() that reads. The index past the call."""
        t, method = self.toks, self.toks[k + 1][1]
        args, j = self.arguments(k + 2)
        vals = [self.value(a) for a in args or []]
        path = None
        if t[k - 1] == ("op", ")"):
            d, s = 0, k - 1                                   # the ( that the ) before the . closes, and the name before it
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
    """The simple commands of a line as the shell cuts it: at every ; & | and newline, and at the ( and ) of a group, that no quote, backslash or
    substitution ($( ), <( ), >( )) holds."""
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
    """The text of a simple command up to its first ; & | or newline, whatever the quotes, without the ( and { a group opens it with: what the plain cut
    of the line makes its first segment."""
    return re.split(r"[;&|\n]", text, maxsplit=1)[0].strip().lstrip("({ \t").strip()


@functools.lru_cache(maxsize=64)
def line_commands(command):
    """{command_key: [simple commands]} of a line and of the text of each substitution in it (simple_commands): where program_strings finds the whole
    program text of a segment that the plain cut ended early."""
    index = {}
    for text in [command] + substitutions(command):
        for sc in simple_commands(text):
            index.setdefault(command_key(sc), []).append(sc.lstrip("({ \t"))
    return index


def program_strings(command, seg):
    """[(text, readable, what)] as handed_strings gives them, for the program text that the interpreter of the segment seg (perl, ruby, python, awk, sed:
    interpreter_of) is given on its command line: a command line for each command it runs and for each file it writes (program_effects), readable True;
    and the reason, readable None, for a program that runs or writes something the guard cannot read, or one a command substitution of the outer shell
    builds. The line is cut at every separator whatever the quotes, which cuts a program such as `perl -e 'a; b'`: the program is read from each whole
    simple command of the line that the segment starts (line_commands), or from the segment itself when none does."""
    toks, i = parsed(seg)
    if i >= len(toks) or interpreter_of(os.path.basename(toks[i])) is None:
        return []
    out = []
    for text in dict.fromkeys(line_commands(command).get(command_key(seg)) or [seg.lstrip("({ \t")]):
        out += command_program(text)
    return list(dict.fromkeys(out))


@functools.cache
def command_program(text):
    """program_strings of one simple command: [(text, readable, what)] of the program texts its interpreter is given (cleared with each call)."""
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

SOURCES = {"source", "."}                                    # run a file in the shell itself, as sh FILE does in a new one
STDIN_NAMES = {"-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"}   # the names of the standard input
SHELL_VALUE_OPTS = re.compile(r"^(?:[-+][A-Za-z]*[oO]|--rcfile|--init-file)$")   # shell options that take the next word (-o pipefail, -euo pipefail, -O extglob, --rcfile F)
SHELL_STDIN_OPT = re.compile(r"^-[A-Za-z]*s[A-Za-z]*$")      # -s: the program is read from the standard input, the words are its arguments
STDIN_REDIR = re.compile(r"^0?(<<<|<<-?|<>|<&|<)(.*)$", re.S)   # a redirection of the standard input: here-string, heredoc, file, descriptor
XARGS_REPLACE = re.compile(r"^(?:-I|-i|--r(?:e(?:p(?:l(?:a(?:ce?)?)?)?)?)?(?:=|$))")   # xargs puts its input into the words of the command (sh -c '{}'); --r is already --replace
PRINTERS = {"echo", "printf"}                                # print the words they are given: the line shows what they write
PASSERS = {"cat", "tee"}                                     # hand their standard input on (cat with no file, tee always)
PRINTF_CONV = re.compile(r"%(?:%|[-+ 0#']*(\*|\d+)?(?:\.(\*|\d*))?([a-zA-Z]))")
FED_NOTE = ("write the script to a file with your file tool and run it with `bash FILE` (a heredoc on the command line is read too)")


def shell_source(prog, rest, pre):
    """Where a shell (or source and .) takes its program from: "string" (sh -c: shell_string reads it), ("file", NAME), "stdin" (sh -s, sh -, no file, a name of
    the standard input, or the words xargs brings from its own), ("either", NAMES, STDIN) when the options cannot be read (read_options: then every word
    past them that is no option may be the file, and for a shell the standard input may be the program too), or None when prog is no shell. The options
    are read as the file and -c paths read them (read_options: bash's one-dash long names, values past redirections). pre: the words before the program
    (xargs among them)."""
    if prog not in SHELLS and prog not in SOURCES:
        return None
    x = next((k for k, t in enumerate(pre) if os.path.basename(t) == "xargs"), None)
    replaces = x is not None and any(XARGS_REPLACE.match(t) for t in pre[x + 1:])
    words, k = [], 0
    while k < len(rest):                                     # the words without the redirections; a process substitution is a word (the name of a file)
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
        ends, k = "c", c + 1                                     # shell_string reads every word after -c
    if "c" in ends:
        return "stdin" if x is not None and (k >= len(words) or replaces) else "string"
    if "s" in ends:
        return "stdin"
    if k < len(words):
        return "stdin" if words[k] in STDIN_NAMES else ("file", words[k])
    return "stdin" if prog in SHELLS or x is not None else None   # no file: the standard input (xargs brings the name of one from it)


def stdin_redirect(toks):
    """The last redirection of the standard input among the words of a command, as (operator, word): ("<<<", TEXT), ("<<", DELIM), ("<", FILE), ("<&", N), or None."""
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
    """True when the outer shell expands the word of the last here-string of a segment (a variable, a substitution or a glob in it, outside single quotes)."""
    words, out = lex(seg), False
    for k, (w, e) in enumerate(words):
        m = re.match(r"^0?<<<", w)
        if m:
            out = e if w[m.end():] else (k + 1 < len(words) and words[k + 1][1])
    return out


def printf_text(fmt, args):
    """What printf FORMAT ARGS prints, close enough to read a command in it: the escapes decoded, a conversion given its argument as it is (%b decoded, %c its
    first character, no width padding), and the format used again while arguments are left."""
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
    """The texts echo or printf prints for its words (the redirections left out): echo's words as they are and with their escapes decoded (echo -e, and sh's
    echo, decode them), printf's format filled in; nothing for printf -v, which assigns."""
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
    """The words of a command without its redirections and the words they name."""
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
    """What the command ps[n] (a piece of a cut) reads on its standard input: (texts, why). texts: the text the line shows for it (a here-string, an echo or a
    printf piped in, through cat and tee); why: what gives it when the guard cannot read it (another program, a file, a descriptor), else None. A heredoc
    gives nothing to read again, since the plain split reads its body as commands, and a command with no redirection and no pipe reads the call's own input."""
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
                return [], "a process substitution"           # `bash < <(curl x)`: the cut that takes the substitution out leaves the < with no word
            return [], ("descriptor %s" % val) if op == "<&" else ("the file %s" % val)
    if ps[n].piped and n > 0:
        return output_of(ps, n - 1, depth)
    return [], None


def output_of(ps, m, depth=0):
    """What the command ps[m] writes to its standard output, as input_of says it: the text of echo and printf (unless the shell builds a word of it), what cat
    with no file and tee hand on, and for any other program its name as the reason."""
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
    """{real path: (index, what)} of every file the pieces of one cut write, the first writer of each (write_targets), seen from the directory here."""
    out = {}
    for m, p in enumerate(ps):
        tick()
        toks, i = parsed(p.text)
        for what, dest in write_targets(toks, i):
            if dest:
                out.setdefault(resolve(here, dest), (m, what))
    return out


def program_fed(ps, n, here):
    """What the shell ps[n] runs when that is not a -c string (shell_string) or a file that was there before the command: (texts, why), as input_of says it.
    Its standard input (sh -s, sh with no file, a name of the standard input, the words of xargs), or a file a command of the same line writes: what
    an echo or printf writes there is read, a heredoc is read already, and any other writer (cp, curl, a download, a copy) is why."""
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
    texts, why = stdin_of(ps, n, toks, i) if src[2] else ([], None)   # options the guard cannot read: the standard input and every file that may be the program
    for name in src[1]:
        more, w = file_fed(ps, name, here)
        texts, why = texts + more, why or w
    return texts, why


def stdin_of(ps, n, toks, i):
    """What the program toks[i] of ps[n] is handed on its standard input or as the words xargs brings, as input_of says it: behind xargs -a FILE (--arg-file)
    the words come from a file, which the guard cannot read (xargs_arg_file)."""
    name = xargs_arg_file(toks, i)
    if name is not None:
        return [], "the file %s that xargs -a reads" % (name or "(a word the guard cannot read)")
    return input_of(ps, n)


def xargs_arg_file(toks, i):
    """The file an xargs before the program at toks[i] reads its input from (-a FILE, -aFILE, a cluster that ends in a, --arg-file FILE, --arg-file=FILE and
    the abbreviations of --arg-file), "" when its name is not on the line, or None when no xargs reads a file."""
    for x in (k for k in range(min(i, len(toks))) if os.path.basename(toks[k]) == "xargs" and not assignment(toks[k])):
        for k, v in xargs_options(toks, x, min(i, len(toks)))[0]:
            t = toks[k]
            value = toks[v] if v is not None else (toks[k + 1] if k + 1 < len(toks) else "")
            name = t.split("=", 1)[0]
            if name.startswith("--"):
                if len(name) > 2 and name.startswith("--a") and "--arg-file".startswith(name):
                    return t.split("=", 1)[1] if "=" in t else value
                continue
            for j, c in enumerate(t[1:], 1):                     # a cluster of short options: a letter that takes a value ends it
                if "-" + c in XARGS_VALUE_OPTS or c in "eil":
                    if c == "a":
                        return t[j + 1:] or value
                    break
    return None


def file_fed(ps, name, here):
    """What the line writes into the file name that a shell of the cut ps runs, as program_fed says it."""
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
    """The option words of the xargs at toks[x], read as xargs reads them up to its first word that is no option (or end): [(index, index of its value
    word or None)] and the index past them. A value is the next word for an option that takes one (WRAP_OPTS, a cluster such as -tI too); a redirection
    between them is the shell's, not a word of xargs."""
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
    """(reps, unread): every replacement string set by an xargs before the program at toks[i], as written (-I R, -IR, -J R, -JR, -iR, --replace=R; -i and
    --replace alone set {}), from the options of each xargs only (a wrapper after it, env -i or stdbuf -i0, sets none), and unread True when one is set
    where the guard does not read it exactly: in a cluster of short options with I, J or i after another letter (-tI@: its rest is taken as the string),
    or by an abbreviation of --replace (--repl=@). reps is None when no xargs stands before the program."""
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
            elif len(name) > 2 and name.startswith("--r") and "--replace".startswith(name):     # --r is already --replace: no other long option of xargs starts with r
                unread = True
                reps.append(t.split("=", 1)[1] if "=" in t else "{}")
    return reps, unread


def xargs_replaced(ps, n):
    """The -c strings a shell behind xargs -I REPL runs, one per item of its input: the string (shell_string) with REPL replaced by the item, for each
    line of each text the line shows on xargs's input (input_of; with -I an item is a line). REPL is the one xargs_replace_of reads. Empty when the input
    cannot be read (program_fed refuses such a shell for it), the replacement cannot be read (bash_skill_refusal refuses such a shell) or the string holds
    no REPL; more than MAX_XARGS lines are refused (TooManyItems)."""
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
    """The reason the program xargs runs comes from its input, or None: a wrapper after xargs with no program written out (`xargs env`, `xargs timeout 60`,
    `xargs xargs`: the input names the program and its words; xargs alone runs echo), or a replacement string (as written, xargs_replacements, also one the
    guard cannot read as a whole) in the program word or in a word between the options of the first xargs and the program (`xargs -I@ @ push`)."""
    reps, _ = xargs_replacements(toks, i)
    if reps is None:
        return None
    if i < len(toks) and os.path.basename(toks[i]) in SHELLS and not any(SHELL_C.match(t) for t in toks[i + 1:]) and \
            not isinstance(shell_source(os.path.basename(toks[i]), toks[i + 1:], toks[:i]), tuple):
        # no -c string and no script written: xargs hands the shell the input as its words, so the input may be -c and a command line
        return ("a shell behind xargs with no -c string and no script written out (%s) takes its options and its command line from the input "
                "(`echo -c 'git push' | xargs sh`), which could be git push or a lead's verb, and is not available to an agent; write the command out"
                % " ".join(toks[i:i + 2]))
    if i < len(toks) and INTERPRETER_NAME.fullmatch(os.path.basename(toks[i])):
        how, text = interpreter_program(os.path.basename(toks[i]), without_redirections(toks[i + 1:]))
        if how in ("none", "open") or (how == "code" and any(r in text for r in reps)) or (how == "script" and any(text.startswith(r) for r in reps)):
            # xargs appends its input after the words, or puts it in place of the replacement string: the program option and its text (-c CODE, also as
            # the first word: -cCODE), or the text alone, come from the input. A script whose name only ends in the input (./{}, tests/{}) stays a file.
            return ("an interpreter behind xargs (%s) with no program written out, or with a replacement string in its program or at the start of its script's "
                    "name, takes its program from the input, which could run git push or a lead's verb, and is not available to an agent; write the program to "
                    "a file with your file tool and run that file, or write the script's name with a directory before the replacement (./{})"
                    % " ".join(toks[i:i + 3]))
    xs = [k for k in range(min(i, len(toks))) if os.path.basename(toks[k]) == "xargs" and not assignment(toks[k])]
    own = {k for x in xs for o in xargs_options(toks, x, min(i, len(toks)))[0] for k in o if k is not None}
    if i >= len(toks):
        # the first word past the options of the first xargs, as xargs reads them: a wrapper there runs what the input names. Any other word is the
        # program in another reading of the options (xargs -I '<f' echo: this reading takes '<f' for a redirection and echo for the value), judged there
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
    """True when toks[k] is an assignment NAME=VALUE that an env between xargs (at x) and the word reads, with every replacement string in the VALUE only:
    the word stays an assignment to that one name whatever the input puts in it (`xargs -I{} env X={} make test`), as `env X="$Y" make test` does. A name
    that decides what runs (RESTRICTED_ENV, RESTRICTED_ENV_PREFIX, STRING_ENV, SOURCED_ENV: PATH, LD_PRELOAD, GIT_SSH_COMMAND, PAGER ...), a replacement
    string the guard cannot read, and a program (toks[i]) that may run a variable's value as code (a shell, source, eval, an interpreter) stay refused."""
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
    """True when path, named from the directory here, is a file in the lib directory of this tool or of the installed copy (real paths), or,
    for a script of the top of the tool (ROOT_SCRIPTS: install.sh), a file in the root of this tool or of the installed copy."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P
    installed = P.installed_tool_root()
    roots = {os.path.dirname(os.path.dirname(os.path.realpath(os.path.abspath(__file__))))} | ({os.path.realpath(installed)} if installed else set())
    top = os.path.basename(path) in ROOT_SCRIPTS
    return os.path.dirname(resolve(here, path)) in (roots if top else {os.path.join(r, "lib") for r in roots})


def pure_campaign_args(args):
    """Only the literal supplied-file check, with no positional campaign ID.

    Keep option values: dropping all '-' words mistakes a filename for a flag.
    Dynamic words and glob expansion cannot establish this exception safely.
    """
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


PY_FLAGS = frozenset("bBdEhiIOPqRsSuvVx?")                  # python's short options with no value; X and W take one (the rest of the word or the next word), c and m end the options
PY_LONG = {"--help": 0, "--version": 0, "--help-env": 0, "--help-xoptions": 0, "--help-all": 0, "--check-hash-based-pycs": 1}   # python's long options: how many words each takes
SHELL_FLAGS = frozenset("abefhkmnptuvxBCEHPTilrD")           # a shell's short options with no value (bash's); o and O take the next word each, c and s say where the program is
SHELL_LONG = {"--rcfile": 1, "--init-file": 1, "--debug": 0, "--debugger": 0, "--dump-po-strings": 0, "--dump-strings": 0, "--help": 0, "--login": 0,
              "--noediting": 0, "--noprofile": 0, "--norc": 0, "--posix": 0, "--pretty-print": 0, "--protected": 0, "--restricted": 0, "--verbose": 0, "--version": 0, "--wordexp": 0}
UNREAD_NAME = re.compile(r"[$`*?\[{]")                      # a file name whose last part has one of these is built or expanded by the shell
BUILT_VALUE = re.compile(r"\$\(|\$\{|`")                    # an option or a value the shell builds: unquoted, it may be cut into more words or none, so where the options end is not known


def is_redirection(t):
    return not t.startswith(("<(", ">(")) and bool(LEADING_REDIR.match(t) or REDIR.match(t))


def past_redirections(rest, k):
    """The index of the first word at or after k that is no redirection (a redirection with its file is skipped): the shell takes redirections out of the
    words before the program sees them, so one written between a wrapper's option and its value (sudo -u 2>/dev/null root) does not take the value's place
    (the reading where a quoted value that looks like a redirection is the value is judged too: skip_wrappers)."""
    while k < len(rest) and is_redirection(rest[k]):
        k += 2 if BARE_REDIR.match(rest[k]) else 1
    return k


def without_redirections(words):
    """The words without the redirections and their targets (the shell takes them out before the program sees its arguments): the target of one that is a
    word of its own is the next word, and one stuck to the operator is that word. A word that reads as a redirection and holds a blank or a separator after its
    operator was one quoted word (quoted_string) and stays."""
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
    """The options of an interpreter (a shell, . or source, python) at the start of its words rest: (k, ends, readable, dirs). k is the index of the first word
    past them (the file, or the -c string of a shell), ends the letters that say the program is not a file (python's c or m, a shell's c or s), readable False
    when the guard cannot read an option (one it does not know, one the shell builds, a shell value stuck to its letter, which bash and zsh read apart, a one-dash
    long name sh may read either way) and dirs the values of source -p. A value is the next word; one that reads as a redirection is not readable, as the
    words carry no quotes: it may be a redirection the shell takes out (bash -o 2>/dev/null errexit, the value is the word after it) or a quoted value
    (python3 -X '<x'), and for source -p both words are kept in dirs; an attached -p value the shell builds (-p${D}) or with a redirection glued to it
    (-p>/dev/null DIR) is kept too, as it is and cut where the shell cuts it (the part before the redirection, or else the next word). A value the shell builds ($(..), ${..}, a backtick: unquoted it may be cut into
    several words) is not readable. Bash reads a long name with one dash too (-rcfile F, -norc) while no short option came before it."""
    py = bool(re.match(r"^python[0-9.]*$", prog))
    k, ends, dirs, shorts = 0, "", [], False

    def value(k):                                            # (the index past the value of an option whose value starts at k, the value or None)
        if k < len(rest) and is_redirection(rest[k]):          # a redirection (-o 2>/dev/null errexit) or a quoted value that reads as one (-X '<x'): not readable
            return k, None
        return (k + 1, rest[k]) if k < len(rest) else (k, None)

    while k < len(rest):
        tick()
        t = rest[k]
        if is_redirection(t):
            k = past_redirections(rest, k)
            continue
        if t == "--" or (t == "-" and prog in SHELLS):          # the end of the options (a shell's `-` too); python's `-` is the standard input, source's a file named -
            k += 1
            break
        if len(t) < 2 or not (t.startswith("-") or (t.startswith("+") and prog in SHELLS)):
            break
        if BUILT_VALUE.search(t) or "<" in t or ">" in t:          # a redirection glued to an option (-X>/dev/null): the value is the next word, unless a quote kept it
            if prog in SOURCES and t.startswith("-p"):           # -p${D}, -p$(..), -p>/dev/null DIR: every directory it may name, for own_named
                v = t[2:]
                cut = re.split(r"&?[<>]", v, maxsplit=1)[0]
                dirs.append(v)                                   # built (a $ or a backtick in it counts as the tool's), or quoted whole
                if cut != v:                                     # a redirection glued: the shell cuts the word there, the directory is the part before it or the next word
                    j = past_redirections(rest, k + 1)
                    dirs += [cut] if cut else rest[j:j + 1]
            return k, ends, False, dirs
        if prog in SOURCES:                                      # source [-p PATH] FILE, -pPATH
            if not t.startswith("-p"):
                return k, ends, False, dirs
            if t == "-p" and k + 1 < len(rest) and is_redirection(rest[k + 1]):    # -p '<x:DIR' NAME or -p 2>/dev/null DIR NAME: both directories (own_named)
                j = past_redirections(rest, k + 1)
                dirs += [rest[k + 1]] + rest[j:j + 1]
                return k + 1, ends, False, dirs
            k, v = value(k + 1) if t == "-p" else (k + 1, t[2:])
            dirs.append(v or "")
            if v is None or BUILT_VALUE.search(v):
                return k, ends, False, dirs
            continue
        name = t if t.startswith("--") else None
        if not py and not name and t.startswith("-") and "-" + t in SHELL_LONG:     # -rcfile, -norc: bash's long name with one dash
            if prog == "sh":                                     # sh may be bash (a long name) or another shell (letters): which is not known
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
            if py and c in "XW":                                 # -X dev, -Xdev, -IX dev
                need = 0 if t[j + 1:] else 1
                break
            if py and c in "cm":                                 # python -c CMD, -m MOD: the options end here
                return k + 1, ends + c, True, dirs
            if not py and c in "cs":
                ends += c
                continue
            if not py and c in "oO":                             # -euo pipefail, -oO errexit extglob: each takes the next word
                if any(x not in "oO" for x in t[j + 1:]):         # -oerrexit: bash takes the next word, another shell may take "errexit"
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
    """Where an interpreter (a shell, . or source, python) finds the file it runs among its words rest: (k, True) when rest[k] is the file, (None, True)
    when it runs no file (-c, -m, -s, a python `-`, no word left), (None, False) when the guard cannot read an option (read_options) or the file's name.
    A redirection, with its file, is neither."""
    k, ends, readable, _ = read_options(prog, rest)
    if not readable:
        return None, False
    if ends or k >= len(rest) or (rest[k] == "-" and re.match(r"^python[0-9.]*$", prog)):
        return None, True
    return (None, False) if UNREAD_NAME.search(os.path.basename(rest[k])) else (k, True)


def scripts_of(prog, rest):
    """The indices in rest of the words that may be the lead-only script (SCRIPTS) an interpreter prog runs, in order: the file it runs (interpreted) when
    that is one; every word that names one when the guard cannot read the options or the file's name (fail closed: the first such word may be a value of
    the options, a source -p directory named like a script such as a tool root named qargi, and the script a later word); when it runs no file (-c, -m,
    -s), the first word that is no option, as before (shell_string reads the string of sh -c again)."""
    if prog not in SHELLS and prog not in SOURCES and not re.match(r"^python[0-9.]*$", prog):
        return []
    k, readable = interpreted(prog, rest)
    if k is None and not readable:
        return [j for j, t in enumerate(rest) if os.path.basename(t) in SCRIPTS]
    if k is None:
        k = next((j for j, t in enumerate(rest) if not t.startswith("-")), None)
    return [k] if k is not None and os.path.basename(rest[k]) in SCRIPTS else []


def own_named(prog, rest, script, here):
    """True when the word script, which the interpreter prog runs with its words rest from the directory here, names the tool's own file (own_script).
    source -p PATH NAME looks a name with no slash up in the directories of PATH (colon-separated; an empty one is the current directory) and not where the
    shell is: each is asked, and a directory the shell builds (a variable, a substitution, a glob) could be the tool's, so it counts as one (fail closed)."""
    if prog in SOURCES and "/" not in script:
        dirs = read_options(prog, rest)[3]
        if dirs:
            return any(UNREAD_NAME.search(d) or own_script(os.path.join(d or ".", script), here) for v in dirs for d in v.split(":"))
    return own_script(script, here)


def module_calls(prog, rest, here, path=()):
    """The word lists that `python -m NAME ARGS` stands for when NAME is one of SCRIPTS and its file is the tool's own (own_script): [FILE, ARGS...], as `python FILE ARGS` has them.
    python looks NAME up in the directory it is started in and in PYTHONPATH (path: its values set in front of the program); lib.NAME from the root of the tool names the
    file too. With options the guard cannot read, every word that may be the -m is read as one (fail closed). A module of that name in another directory is the project's own."""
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
    """True when the text of a segment may hold a redirection operator that is quoted or escaped, so that a word which reads as a redirection, and the word after
    it, may be arguments the program receives: a blank-separated piece of the text with < or > and a quote or a backslash in it, or an ANSI-C or locale string
    ($'..', $"..") anywhere (it may spell one). Fails closed: a quoted file name glued to its operator (<"$f") counts too."""
    return "$'" in seg or '$"' in seg or any(("<" in c or ">" in c) and re.search(r"['\"\\]", c) for c in seg.split())


def piece_end(text, quote):
    """(the quote open at the end of a piece of the plain cut, given the one open at its start, as quote_after says it; True when the piece ends in a
    backslash that escapes the separator after it). A # that starts a word outside a quote starts a comment, whose quotes and backslashes are text."""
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
    """The command of piece n of a cut (its words toks, the program at i) read on past the separators the plain split cut inside a quote or after a backslash,
    when xargs stands in it before the program (or there is no program) and the piece ends inside a quote or in a backslash: `xargs -I'v;' qargi lead 'v;'
    export` is cut into `xargs -I'v` and `' qargi lead 'v` and so on, and `xargs -Iv\\; git v\\; origin HEAD` into `xargs -Iv\\` and `git v\\`, which puts the
    replacement string and the program in different pieces, so the program is judged with no xargs in front and the replacement seen as v. The pieces up to
    the one that closes the quote and ends in no backslash are joined: with a blank in place of a separator inside a quote, and with \\x01 and a blank in place
    of an escaped one (the backslash and the separator), each a character the guard cannot match (XARGS_PLAIN): every reading of the command then carries
    the replacement as unreadable, and xargs in front of its program. None when the piece is no such one. A command that runs past MAX_XARGS more pieces,
    or whose joined text the guard cannot cut into words (a quote it cannot pair), is refused (XargsUnjoined)."""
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


XARGS_PLAIN = re.compile(r"(?:[A-Za-z0-9_@%+.,:=^]|\{\})(?:[A-Za-z0-9_@%+.,:=^-]|\{\})*\Z")   # a replacement string the guard matches in a word exactly as xargs does
# (a brace only as the pair {}: bash expands -I{a,b} and -I{1..2} into other words before xargs sees them, and a ~ that starts a word into the home directory)


def xargs_replace_of(toks, i):
    """The replacement string the xargs before the program at i set (xargs_replacements, every xargs in front of it), "" when the guard cannot read it: more
    than one string set (-I{} -I@, or by two xargs), one set in an option cluster with I, J or i in it or by an abbreviation of --replace, an empty one, or
    one with any character but the plain ones of XARGS_PLAIN, or with - first; None with no xargs or no replacement."""
    reps, unread = xargs_replacements(toks, i)
    if not reps:
        return None
    # Any other character may be read differently than xargs reads it: area and verb selection skips options (a leading -), cuts words at a closing
    # parenthesis, takes out what reads as a redirection, and the plain split cuts a word at a quoted ; | & or newline; a quote, a blank, a $, a
    # backslash or a glob character may stand for something else in the words xargs is given. Such a replacement could stand in any word.
    if unread or len(set(reps)) > 1 or not reps[0] or not XARGS_PLAIN.match(reps[0]):
        return ""
    return reps[0]


def skill_verb(prog, rest, via_xargs=False, here=".", exe=None, quoted_ops=True, xargs_rep=None, braces=True, path=()):
    """The reason a qargi command (or the script behind it, run directly) is a verb that changes a skill, or None. via_xargs: xargs
    stands before the program, so its arguments come from standard input, where --write could be. here: the directory the command runs
    in, and exe: the word that names the program, for the scripts that are only the tool's own (OWN_ONLY). The words are read twice: as they are
    (a quoted '>' that reads as a redirection is an argument) and without the redirections (the shell takes them out, so a redirection written after
    the program or the area word hides no verb); the command is refused when either reading is a refused one. braces: as program_blocked takes it. path: the
    directories of a PYTHONPATH set in front of the program, for a script named as a module (module_calls)."""
    for words in module_calls(prog, rest, here, path):
        why = skill_verb(prog, words, via_xargs, here, exe, quoted_ops, xargs_rep, braces)
        if why:
            return why
    why = skill_verb_reading(prog, rest, via_xargs, here, exe, None, False, quoted_ops, xargs_rep, braces)
    if not why and any(is_redirection(t) and not quoted_string(t) for t in rest):
        why = skill_verb_reading(prog, rest, via_xargs, here, exe, None, True, quoted_ops, xargs_rep, braces)
    return coded(why, "member-lead-verb") if why else None


def skill_verb_reading(prog, rest, via_xargs, here, exe, at, strip, quoted_ops=True, xargs_rep=None, braces=True):
    """skill_verb for one reading of the words: strip True reads the words that name the area and the verb without the redirections and their targets. quoted_ops
    False says no operator of the segment is quoted or escaped (quoted_operator), so the options that open a verb to outside hosts or to the archive (--online,
    --archive-unmanaged, a word the guard cannot read) are looked for in the words the script receives, without the redirections and their files. xargs_rep: the
    replacement string of an xargs in front (xargs_replace_of), "" when it cannot be read."""
    # a ) with no ( in a word closes a substitution or group whose start the plain split cut off (`printf -v x 'b[%s(true; qargi upgrade)]' $`
    # runs `qargi upgrade` in an arithmetic subscript): the command ends there, so the verb is read without it
    cut = [t.split(")")[0] if ")" in t and "(" not in t else t for t in rest]
    # xargs sees the uncut words. If shortening a word loses a match, we cannot safely locate the replacement.
    if xargs_rep and any(raw != word and xargs_rep in raw and xargs_rep not in word for raw, word in zip(rest, cut)):
        xargs_rep = ""
    words = [t for t in (without_redirections(cut) if strip else cut) if not t.startswith("-")]
    name, script = prog, exe or prog
    if prog not in SCRIPTS and at is None:               # also a script a shell runs, or sources into itself (`. install.sh` runs it as `sh install.sh` does)
        for k in scripts_of(prog, cut):                  # past the interpreter's options and their values (python3 -X dev, bash -o errexit); each word that may be it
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
    argv = cut if prog in SCRIPTS else cut[k + 1:]       # the words the script is given, options too: with no quoted operator, without the redirections
    if not quoted_ops:                                   # (`< --online` reads a file of that name, `< "$f"` names none); with one, a word read as a redirection may be an argument
        argv = without_redirections(argv)
    online = next((t for t in argv if online_word(t)), None)
    if online:                                           # --online lets a verb reach outside hosts (research, a registry, an origin): the lead's, audited, in any verb
        return OwnReason("%s with %s reaches outside hosts (research, a registry or a pack's origin), which is the lead's to do; run the verb without it, which reads the "
                         "last result and fetches nothing, or report in your task output what you need looked up" % (name if name != "qargi" else "qargi " + " ".join(words[:2]), online))
    grant = next((t for t in argv if grant_word(t)), None) if not (name == "grant.py" and words[:1] == ["verify"]) else None   # the verifier of a grant reads the grant file it is given with --grant
    if grant:                                            # --grant uses a grant in place of the owner's words: the lead's, whatever the verb
        return OwnReason("%s with %s uses a grant in place of the owner's words, and a member holds no grant and is not available to one; report in your task output the "
                         "operation that needs approval" % (name if name != "qargi" else "qargi " + " ".join(words[:2]), grant))
    if name in ("research.py", "research_fetch.py"):     # the research verb and its fetcher: any use reaches outside hosts or writes the lead's research records
        return OwnReason("lib/%s is research (qargi discover research): it fetches from outside hosts and writes the lead's research records (STATE/research), and is the lead's "
                         "to run; report in your task output what you need researched" % name)
    if name in ("packs_origin.py", "packs_txn.py", "packs_run_draft.py"):   # the acquisition, the library transaction and the draft import behind skill|tool import, update and seal
        return ("lib/%s is behind qargi skill|tool import, update and seal (it fetches a pack from its origin, changes the pack library or imports a run's draft) "
                "and is not available to an agent" % name)
    if name == "checkout_exclude.py":                    # the writer of the checkout's exclude file: only qargi's own link, agent and install verbs change it
        return OwnReason("lib/checkout_exclude.py writes the checkout's exclude file (the line each qargi writer adds for a file it puts in a checkout), which only the "
                         "lead's link, agent and install verbs change, and is not available to an agent; report in your task output a file that needs hiding")
    if name == "packs_audit.py" and via_xargs and (not words or xargs_rep == "" or (xargs_rep and xargs_rep in words[0])):
        # xargs appends its input after the words it is given: with the verb written out the input is operands; with none, or a replacement string that may
        # stand in the verb, the input could be store or archive-apply
        return OwnReason("packs_audit.py through xargs with no verb written out, or with a replacement string (-I, -i, --replace) that may stand in it, takes its verb "
                         "from the standard input, where store (skill accept) or archive-plan|archive-apply (the archive of a checkout's unmanaged files) could be, and "
                         "is not available to an agent; write the verb out (inventory, report and acceptance only read; scan and target write the file they are given)")
    if name == "packs_audit.py" and words[:1] and words[0].startswith("archive"):   # archive-plan and archive-apply move a checkout's unmanaged files into the lead's backups; inventory reads
        return OwnReason("packs_audit.py %s plans or moves the unmanaged files of a checkout into the lead's backups (qargi packs check --archive-unmanaged, from a plan and a "
                         "token) and is the lead's to run (packs_audit.py inventory only reads and is allowed); report the unmanaged files in your task output" % words[0])
    if name == "refusal.py":
        # basis store writes a plan record (STATE/plans/TOKEN.json, context lead, which qargi plan show presents as the lead's evidence) and basis scratch the
        # copy a dry run compares with; refuse, notice, check, page, sites and basis moved print or read. A verb the guard cannot read (a variable, a
        # substitution, a glob) could be either, and so could the standard input of xargs where no verb, or no word after basis, is written out
        unread = [t for t in words[:2] if any(c in t for c in UNREADABLE)]
        first, second = (words + ["", ""])[:2]
        if (first == "basis" and second not in ("moved",)) or (unread and (first == "basis" or unread[0] == first)) \
                or (via_xargs and (not words or first == "basis" or xargs_rep == "" or (xargs_rep and xargs_rep in first))):
            return OwnReason("lib/refusal.py %s writes a plan record in the lead's state (STATE/plans), which qargi plan show presents as the lead's evidence, and "
                             "is the lead's to run (refusal.py refuse, notice, check, page, sites and basis moved only print or read and are allowed, but a verb "
                             "written out); report in your task output the plan you need" % (" ".join(words[:2]) or "(no verb)"))
        return None
    # These scripts take the area or verb as their first word. The plan scripts return before the common verb check below.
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
    if name == "linker.py":                              # the engine behind packs link and unlink: any use of it is the verb
        words = ["packs", "link"]
    if name == "install.sh":                             # the tool's installer: it writes and removes the user's skills, agents and install records, outside every path the guard reads
        return OwnReason("install.sh of the tool installs, refreshes and uninstalls qargi (the links in the skills and agents directories and the install records) and is the lead's "
                         "to run; an install.sh of the clone you work in stays yours, and a change to the tool's install you report in your task output")
    if name == "install_record.py":                      # the engine behind install.sh: uninstall and apply remove and relink outside every path the guard reads
        return OwnReason("lib/install_record.py of the tool is the install engine install.sh runs: its uninstall and apply remove and relink the skills, agents and "
                         "files the install records list, and it is the lead's to run; one of the clone you work in stays yours, and a change to the tool's "
                         "install you report in your task output")
    if name == "render.py":
        return "lib/render.py is the renderer of member definitions and can run the command a definition names; it is not available to an agent"
    if name == "env.py":                                 # qargi env: show reads; plan and apply are refused below
        words = ["env"] + words
    if name == "env_apply.py":                           # the library of env plan and apply: any use of it is the verb
        words = ["env", "apply"]
    if name == "discover.py":
        words = ["discover"] + words
    if name == "cloud.py":
        words = ["cloud"] + words
    if name == "medium.py":                              # qargi medium VERB runs lib/medium.py VERB: list, show, check and lint read; the judge's verbs are the lead's
        words = ["medium"] + words
    if name == "artifact.py":                            # qargi artifact VERB runs lib/artifact.py VERB: check reads a pointer; import, show and list are the lead's
        words = ["artifact"] + words
    if name == "generator.py":                           # qargi generator VERB runs lib/generator.py VERB: list, show and lint read
        words = ["generator"] + words
    if name == "gate.py":                                # qargi gate VERB runs lib/gate.py VERB: check reads a ledger key; run, merge, gc-subjects and key are the lead's
        words = ["gate"] + words
    if name == "gate_merge.py":                          # the merge behind gate merge: any use of it is the verb
        words = ["gate", "merge"]
    if name == "render_verbs.py":                        # qargi render VERB runs lib/render_verbs.py VERB: every verb is the lead's
        words = ["render"] + words
    if name == "render_adapter.py":                      # the broker command of the render gate: any use of it is the lead's
        words = ["render", "adapter"]
    if name == "upgrade.sh":
        words = ["upgrade"] + words
    if name == "marshal.sh":
        words = ["marshal"] + words
    if name == "feature.sh":
        words = ["feature"] + words
    if name == "branch.sh":
        words = ["branch"] + words
    if name in ("changelog.sh", "changelog_numbers.py"):   # the script of the verb and its library: any use is the verb
        words = ["changelog"] + words
    if name == "upstream.sh":
        words = ["upstream"] + words
    if name == "backlog.sh":
        words = ["backlog"] + words
    if name == "backlog.py":                             # the library of backlog list and done: a direct call can apply a done with no plan, so any use of it is the verb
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
    if name in ("grant.sh", "grant.py"):                 # qargi grant VERB runs lib/grant.sh VERB; lib/grant.py verify only reads the files it is given
        words = ["grant"] + words
    if name in ("grant_ledger.py", "grant_cond.py"):     # the use ledger and the conditions of a use: any use of them is a grant verb
        words = ["grant", "ledger"]
    if name == "release_sign.py":                        # the record of a signature and the checks of release sign: any use of the script is the verb
        words = ["release", "sign"]
    if name == "packs_link.py":                          # plan and apply both: any use of the script is the verb (the shell makes its inputs)
        words = ["packs", "unlink" if "unlink" in words[:2] else "link"]
    if name == "project_link.py":                        # plan, apply and members-dir alike: any use of the script is the verb (the shell checks the plan token)
        words = ["project", "unlink" if "unlink" in words[:2] else "link"]
    if name == "jsonplan.py":                            # the --json wrapper: AREA VERB ... (it runs the bin/qargi beside it); the verb it runs is judged as if it were called by name
        words = [w for w in words if w != "--json"]
    if name == "local_run.py":                           # any use of the script is `local run`
        words = ["local", "run"]
    if name == "local.sh":
        words = ["local"] + words
    if name == "agent.sh":
        words = ["agent"] + words
    if name == "team.sh":
        words = ["team"] + words
    if name == "project.sh":
        words = ["project"] + words
    if name == "gated_answers.py":                       # store behind the dedicated provider and member-skills gates
        return "lib/gated_answers.py stores models.extensions, models.accept_no_barrier, models.reads_ack and packs.member_skills, as well as models.accept_no_sandbox and models.runtime_exec, for the verbs that have a plan token and is not available to an agent"
    if name == "owned_approval.py":                      # record and forget change the copy; any use of the script is refused
        return "lib/owned_approval.py stores the lead's approved copy of runs.owned_refs, which says which refs clean accepts, and is not available to an agent: propose the pattern in your report"
    if name == "attempts.py":                            # the lifecycle of the runs: reading commands are open, with the command written out
        if words[:1] and words[0] in ATTEMPTS_READ and not (via_xargs and (xargs_rep == "" or (xargs_rep and xargs_rep in words[0]))):
            return None
        return OwnReason("lib/attempts.py %s changes the lead's lifecycle record of a run (the refs it is compared with, whether its member ended, what may be removed), and is not "
                         "available to an agent; the commands that only read (show, gate, base-sha) are allowed, written out" % (words[0] if words else "(no command)"))
    if name == "run_owner.py":
        return OwnReason("lib/run_owner.py changes the lead's record of which agent works in which run, and is not available to an agent; report in your task output the run "
                         "you need freed")
    if name == "guard.py" or (name in ("qargi", "jsonplan.py") and words[:1] == ["__guard"]):
        return OwnReason("qargi __guard is run by the hook: fed by hand it would tie any agent to any run, and it is not available to an agent")
    if name == "suite_env.py":                           # approved set and forget change the accepted declaration; approved get and check, and every other command, do not
        unread = [t for t in words[:2] if any(c in t for c in UNREADABLE)]
        if (words[:1] == ["approved"] and (words[1:2] not in (["get"], ["check"]) or "set" in words[2:] or "forget" in words[2:])) or (unread and unread[0] == words[0]) \
                or (via_xargs and (not words or xargs_rep == "" or (xargs_rep and any(xargs_rep in w for w in words[:2])))):
            return OwnReason("lib/suite_env.py %s changes the declaration of verify.environment the lead accepted (feature and release verify compare the stored answer with it), and is "
                             "not available to an agent; approved get and approved check only read and are allowed, written out" % (" ".join(words[:2]) or "(no command)"))
        return None
    if name == "lib.sh":
        return OwnReason("lib/lib.sh of the tool gives the shell the functions qargi's verbs change the lead's registry and lifecycle records with, and is not available to an "
                         "agent; run the qargi verb you need, or report in your task output what is missing; a lib.sh of the clone you work in stays yours")
    if name == "packs_audit.py":                         # only `store` writes accepted.json; scan, report, target and acceptance read (scan and target write the file they are given)
        if words[:1] != ["store"] and not any("$" in w or "`" in w for w in words):
            return None
        words = ["skill", "unaccept" if "unaccept" in words[:2] else "accept"]
    if name in ("history.py", "history_write.py"):       # the script behind the verb and the one that appends to it: any use is the verb
        words = ["history"] + words
    if name == "signoff.py":                            # the script behind feature review, which writes the mark of a sign-off: any use is the verb
        words = ["feature", "review"] + words
    if name == "prefs.py":                               # the store of the owner's rules: any use of the script is the verb
        words = ["prefs"] + words
    if name in ("suite.sh", "suite_queue.py", "suite_serve.sh", "suite_remote.py"):   # the script behind the verb, the one that takes the slot and the two of suite serve: any use is the verb
        words = ["suite"] + words
    if name == "marshal_handoff.py":
        words = ["marshal", "handoff"] + words
    if name in ("provider.py", "provider.sh"):
        words = ["provider"] + words
    if name in ("tierplan.py", "memplan.py"):          # apply writes the tiers and plan-init/plan-move write a plan file; plan (--out) writes a plan file; show only reads
        return MemoryReason("%s %s changes a memory tier and is not available to an agent; %s" % (name, words[0], MEMORY_NOTE)) \
            if words[:1] in (["apply"], ["plan-init"], ["plan-move"], ["plan"]) else None
    if name in ("memory.sh", "tierwrite.sh"):
        words = ["memory"] + words
    if name == "lead.sh":                                # qargi lead VERB runs lib/lead.sh VERB
        words = ["lead"] + words
    if name == "cred.sh":                                # qargi credential VERB runs lib/cred.sh VERB: setup records the cloud lead's push grant, check only probes
        words = ["credential"] + words
    if name == "lead_state.py":                          # lead state export|import and lead move-check run lib/lead_state.py VERB: any use but move-check is lead state
        words = ["lead", "move-check"] if words[:1] == ["move-check"] and not via_xargs else ["lead", "state"] + words
    if name == "review.sh":                              # qargi review VERB runs lib/review.sh VERB: all but check are the lead's
        words = ["review"] + words
    area, verb = (words + ["", ""])[:2]
    if via_xargs and name in ("qargi", "jsonplan.py") and (not area or xargs_rep == "" or (xargs_rep and xargs_rep in area)):
        # through xargs with no area on the line (`echo lead state import x | xargs qargi`), or with a replacement string that may stand in it, the area
        # and its verb come from the standard input, where any verb of the lead could be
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
    # Only these literal top-level commands take operands here without dispatching a verb.
    # Keep unknown areas and direct calls of the scripts behind qargi closed.
    operand_only = name == "qargi" and area in ("doctor", "help", "status") and argv[:1] == [area]
    if via_xargs and xargs_rep is not None and not operand_only:
        candidate = verb
        if name in ("qargi", "jsonplan.py") and "--project" in argv:
            # The value of --project is an operand, even when the command takes no verb (doctor --project {}).
            # Use the same reading of quoted redirects as the area and verb above.
            args = without_redirections(argv) if strip else argv
            positional = [w for i, w in enumerate(args) if not w.startswith("-") and (not i or args[i - 1] != "--project")]
            candidate = (positional + ["", ""])[1]
        if xargs_rep == "" or xargs_rep in candidate:
            return OwnReason("qargi through xargs with a replacement string in the verb takes its verb from the input, which could select a lead's verb; "
                             "write the area and the verb out on the line")
    if area == "lead" and verb == "state":
        # export writes the lead's state, its records and its handoff note into a bundle, which a member never holds; import takes a bundle into the lead's
        # configuration, state and repository, from a plan, a token and the owner's words
        return OwnReason("qargi lead state %s is the lead's (export writes the lead's state and its handoff note into a bundle, import takes a bundle into the lead's "
                         "configuration, state and repository from a plan and the owner's words); qargi lead move-check only reads and is allowed; report in your task "
                         "output what you need moved" % ((words + ["", "", ""])[2] or "(no verb)"))
    if area == "credential" and verb == "setup":
        # setup lead-push stores the lead's write token, writes it into a vault and records the cloud lead's push grant (lead.push.cloud branches) under its plan
        # token and the owner's words; check only probes a token and stays open
        return OwnReason("qargi credential setup stores the lead's write token and records the cloud lead's push grant (lead.push.cloud) and is not available to an agent; "
                         "report what you need in your task output")
    if area == "lead" and verb in ("grant", "revoke"):
        # grant creates or rotates the cloud lead's push grant (credential setup lead-push with the owner's words typed at the terminal), revoke takes it away;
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
        # renumber writes the changelog of a work tree and only --check reads; a --check that is the value of --project is no flag, and a word a variable
        # or a substitution builds could be anything. Help alone reads.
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
        # qargi flow plan check only reads a plan file, and the pure reader (python3 lib/run_plan.py plan check FILE, as lib/backlog_graph.py is for the backlog graph)
        # has no write verb and stays open; the command is reserved for the lead under the current CLI policy, and a verb added to flow later gets no member permission.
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
        # qargi suite run takes the slot of the queue of the whole-suite runs of the lead's user and runs a command in it, status reads the queue, quiet sets (or shows) the quiet
        # start of the lead's host, the bound that holds the lead's whole-suite runs back while the host is busy, and serve runs the suite for another host and signs with the lead's
        # key; lib/suite.sh, lib/suite_queue.py, lib/suite_serve.sh and lib/suite_remote.py are the scripts behind them. A member's own checks run in its clone and never wait in the lead's queue.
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
        # need, interpret, decide, brief, close and supersede record or decide a need in the lead's records, with an audit line; list and show only read. Through xargs the
        # verb, or --online, comes from the standard input
        return OwnReason("qargi capability %s records or decides a capability need in the lead's records (STATE/capabilities) and is the lead's to run (qargi capability "
                         "list and show only read and are allowed, but not through xargs); state the need in your task output" % (verb or "(no verb)"))
    if area == "medium" and (via_xargs or verb not in MEDIUM_READ):
        # list, show, check and lint read a medium pack and change nothing; every other verb, and one added later, is the lead's (through xargs the verb comes from the input)
        if verb in ("judge", "judge-record", "judged") and not via_xargs:
            return OwnReason("qargi medium %s is the lead's (a judge's run is prepared, recorded and read by the lead, in the lead's state, STATE/media, so that the producer of "
                             "a spec never sees or shapes its judge); report the spec file in your task output" % verb)
        return ("qargi medium %s changes a medium pack in the library and is not available to an agent (qargi medium list, show, check and lint only read and are allowed, "
                "but not through xargs)" % (verb or "(no verb)"))
    if area == "artifact" and (via_xargs or verb not in ARTIFACT_READ):
        # check reads a pointer and, in a member's run, no store; import, show, list and any verb added later write or read the lead's store (through xargs the verb comes from the input)
        return OwnReason("qargi artifact %s is the lead's: it writes or reads the lead's artifact store (STATE/artifacts), which a member never reads (qargi artifact check "
                         "of a pointer in your clone is allowed, but not through xargs); report the file in your task output and the lead imports it" % (verb or "(no verb)"))
    if area == "grant" and (via_xargs or verb not in GRANT_READ):
        # key init makes a grantee key, draft and issue make a grant (issue also needs the owner's key), sub makes a child grant, revoke, review and uses write or read the
        # lead's ledger, export and import move grants in and out of the lead's state; list and show only read (through xargs the verb comes from the input)
        return OwnReason("qargi grant %s makes, changes, moves or reads the lead's grants, their use ledger or a grantee key (STATE/grants, credentials/grantee_*), and a member "
                         "holds no grant (qargi grant list and show only read and are allowed, but not through xargs); report in your task output the operation that needs approval"
                         % (verb or "(no verb)"))
    if area == "gate" and (via_xargs or verb not in GATE_READ):
        # check verifies a key and writes nothing; run signs with the lead's gate key and appends to the lead's ledger, merge moves a long-lived branch,
        # gc-subjects deletes refs of the lead's repository and key reads the lead's key (through xargs the verb comes from the input)
        return OwnReason("qargi gate %s is the lead's: run signs a check record with the lead's gate key and appends it to the lead's ledger, merge merges on a "
                         "passing record, gc-subjects deletes subject refs and key reads the lead's key (qargi gate check only reads and is allowed, but not "
                         "through xargs); report in your task output the checks you ran and the tree they passed on" % (verb or "(no verb)"))
    if area == "render":
        # every verb of the render gate is the lead's: it signs with the lead's gate key, writes the lead's intent journal and held receipts (STATE/render-gate),
        # runs the broker command of the project's answers and spends under the owner's envelope; a verb added later is too
        return OwnReason("qargi render %s is the lead's: the render gate signs with the lead's gate key, keeps the lead's intent journal and receipts "
                         "(STATE/render-gate) and spends under the owner's envelope; report in your task output what should be rendered" % (verb or "(no verb)"))
    if area == "generator" and (via_xargs or verb not in GENERATOR_READ):
        # list, show and lint read a generator pack and change nothing; every other verb, and one added later, is the lead's (through xargs the verb comes from the input)
        return ("qargi generator %s changes a generator pack in the library or spends, and is not available to an agent (qargi generator list, show and lint only read and "
                "are allowed, but not through xargs)" % (verb or "(no verb)"))
    if (area, verb) in ONLINE_OPEN and (via_xargs or any(any(c in t for c in UNREADABLE) for t in argv)):
        return OwnReason("qargi %s %s with a word the guard cannot read (a variable, a substitution, a brace or a glob, or the input of xargs) could be given %s, which reaches "
                         "outside hosts and is the lead's to do; write the words out" % (area, verb, ONLINE))
    if (area, verb) == ("packs", "check") and (via_xargs or any(archive_word(t) or any(c in t for c in UNREADABLE) for t in argv)):
        # packs check only reads; with --archive-unmanaged it plans, and with the token moves, a checkout's unmanaged files into the lead's backups. A word the
        # guard cannot read, or the input of xargs, could be that flag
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
        # the models answers choose the runtime and what counts as a read-only barrier: they have gated verbs (provider enable, provider accept),
        # and project set has no plan token, so a member may not set any of them (the owner may). The path is the second word after set. A path
        # that is missing (a substitution split the command, or xargs brings the words), or that a variable, a substitution, a brace or a glob
        # builds, is not read here and is refused
        if via_xargs or len(words) <= 3 or any(c in words[3] for c in UNREADABLE):
            return "qargi project set takes a path the guard cannot read here (it is missing, or comes from xargs, a variable, a substitution, a brace or a glob), and a models answer is not available to an agent"
        why = member_kept_answer(words[3])
        if why:
            return why
    if area == "provider" and verb == "accept":
        if any(t.split("=")[0] in ("--executable", "--clear") for t in cut):     # words has no option: they are read from the uncut line
            return "qargi provider accept --executable|--clear pins the program a runtime's members are started with (models.runtime_exec) and is not available to an agent"
        return "qargi provider accept records that you accept a provider with no read-only barrier and is not available to an agent"
    if area == "provider" and verb == "check":
        return "qargi provider check records what it verified of a library pack (and may run the pack's code) and is not available to an agent"
    if area == "provider" and verb == "adapter-run":
        return "qargi provider adapter-run runs the adapter of a runtime, and with --check makes a private copy of a library adapter, and is not available to an agent"
    if area == "provider" and verb not in PROVIDER_READ:
        return "qargi provider %s changes the provider definitions and is not available to an agent" % verb
    stripped = without_redirections(words)               # the reading where every redirection is one (the shell takes it out); words is the one where a quoted one is an argument
    if area in ("feature", "release") and ("verify" in words[1:4] or "verify" in stripped[1:4]):
        # a waiver of a part of verify.environment is the owner's words: the shell refuses it in a member run (in_member_run), but a member
        # that another session started has no member mark and works outside its run directory, so the guard refuses the option with --approved (the attempt without --approved
        # only prints a token and stays open). A word the guard cannot read (a variable, an array expansion, a substitution, or xargs) can split into several
        # words and carry both options, so any such word is refused, as a path of the answers command is
        argv = cut if prog in SCRIPTS else cut[k + 1:]
        raw = argv
        argv = without_redirections(raw)       # the shell takes a redirection and its target out of the words: a redirect to a path built from a variable is no argument of the verb
        unreadable = via_xargs or any(any(c in t for c in UNREADABLE) for t in argv)
        # the words carry no quotes, so a quoted '>' reads as a redirection and would take the next word (--approved) with it: the two options are looked for in the raw words too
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
    # qargi env: show only reads files, so a member may run it. plan runs the project's dry-run command (make -n still runs $(shell ...) and + lines) and
    # apply runs its bootstrap: both run project code, with the lead's rights and terminal, and are the lead's. A verb held in a variable could be either
    if area == "env" and (verb in ENV_LEAD or builds_word(verb)):
        return ("qargi env %s runs the project's dry-run or bootstrap command, which is project code, with the lead's rights, and is not available to an agent "
                "(qargi env show only reads); report what you need in your task output" % (verb if verb in ENV_LEAD else "plan|apply"))
    # the verb publish is looked for in the raw words (a quoted '>' reads as a redirection and would take the word after it, publish, with it) and in the words without the
    # redirections (two or more real ones before it push it out of the first three raw words); a verb held in a variable could be publish too, and there a redirection's
    # target is no verb, so the variable test reads the words without the redirections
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
    """The reason a segment writes under a protected location, or None (the heuristic the docstring describes). i is past the last word when the segment
    is redirections alone. assigned: the variables the line sets (a target built from one is judged by unresolved_root)."""
    prog, rest = (os.path.basename(toks[i]), toks[i + 1:]) if i < len(toks) else ("", [])
    xargs = any(os.path.basename(t) == "xargs" for t in toks[:i])
    args = operands(rest, xargs)
    cands = list(write_targets(toks, i))
    direct = 0 if prog == "patch" and patch_tries(rest) else len(cands)     # the rest are operands, of which some are only read
    for words in [args] if prog in SCRIPTS else [operands(rest[k + 1:], xargs) for k in scripts_of(prog, rest)]:   # a script an interpreter runs, past its options (bash -o errexit lib/packs.sh packs render)
        if words[:2] == ["packs", "render"]:                 # render writes its output directory: judge every operand
            cands += [("qargi packs render", c) for t in words[2:] for c in {t, t.split("=", 1)[-1]}]
    if prog == "find" and any(t in FIND_ACTIONS for t in rest):
        removes = "-delete" in rest or any(os.path.basename(t) in DESTRUCTIVE for t in rest)        # find -delete and -exec rm walk the tree below the path and remove it
        cands += [("find -delete" if removes else "find", t) for t in rest if not t.startswith("-") and t not in ("(", "!")][:8]
    cands += git_pathspec_targets(toks, i, here)
    if prog == "tar":
        cands += [(prog, a) for a in tar_targets(rest)]
    elif prog in EXTRACTORS:
        for t in rest:
            cands += [(prog, c) for c in {t, t.split("=", 1)[-1], t[2:] if t.startswith("-") and not t.startswith("--") else t}]
    linker = prog if prog in ("ln", "link") or (prog == "cp" and any(LINK_FLAGS.match(t) or t in ("--link", "--symbolic-link") for t in rest)) else None
    if prog == "rsync":                                      # rsync --link-dest=DIR: the files it makes are hard links of DIR's
        for k in range(len(rest)):
            v = option_value(rest, k, ("--link-dest",))
            root = protected(resolve(here, v), True) if v else None
            if root and root not in key_dirs():
                return OwnReason("rsync --link-dest %s makes links to %s (or a directory that holds it), a protected location, under names the guard cannot follow in the "
                                 "same command line; link to something else" % (v, root))
    if linker:                                               # ln -s PROT DST; echo x > DST/x (and cp -l|-s|--link, link): the link is a name the guard has not seen when the write is judged
        links, homes, made = link_places(rest, args, here)
        away = any(h != real_dir(here) for h in homes)      # the link is made in another directory, where a word a glob makes is resolved whatever its name
        for a in links:
            tick()
            for one in brace_expand(a):
                why = unresolved_root(linker, one, here, assigned, True)   # a link to what a variable names: judged as that directory taken whole
                if why:
                    return why
                for word in [one] + glob_words(one, here, None if away else could_take):   # a glob source: each word the shell makes of it, judged as the source written out (h?/skills as hl/skills)
                    heres = [here] + (homes if not word.startswith(("/", "~")) else [])
                    for h in heres:
                        root = protected(resolve(h, word), True)
                        if root and (root not in key_dirs() or h != here):   # a link to the credentials directory read from here is the signing key's own refusal (key_read), with its own reason
                            return OwnReason("%s of %s makes a link to %s (or a directory that holds it), a protected location, under a name the guard cannot follow in the same command line; "
                                             "link to something else" % (linker if linker != "cp" else "cp with a link option", a, root))
                    name = os.path.basename(word.rstrip("/"))
                    for d in made if name not in ("", ".", "..") else ():
                        root = protected(os.path.join(d, name))   # the link itself: DIR/NAME, made where a skills directory would be
                        if root:
                            return refusal_text(linker, os.path.join(d, name), root)
    for n, (what, dest) in enumerate(cands):
        tick()
        if not dest or dest.startswith("-") and dest != "-":
            continue
        for one in brace_expand(dest):                       # cp a DIR/{x,packs}/: each word it stands for
            over = what in COPY_OVER and copy_over(prog, rest, one, here)    # a copy into (or over) the directory: judged as mv judges its destination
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
                continue                                     # only a directory above the protected location, and what is moved or copied into it neither is, holds nor meets one
            root = protected(full, takes_whole(what) or what == "find -delete" or over) or (unpacked_over(what, full) if n < direct else None)
            if root:
                return refusal_text(what, dest, root)
    return None


NAME_ONLY = {"rm", "rmdir", "unlink", "rename", "mv", "ln", "mkdir", "mkfifo", "sed -i", "perl -i", "awk -i inplace", "patch", "tar", "unzip", "find -delete",
             "install", "flock"}   # they remove or replace a name, or make a new file (install removes the destination first): no other name of the file changes


def hard_linked(what, dest, full, here, rest, assigned=None):
    """The reason a write lands in an existing regular file that has more than one name (a hard link), or None. A write through any name changes the one
    file, so `printf x > notes.txt`, with notes.txt a second name of a skill's SKILL.md or of a record of the run, changes that file, and no path the
    guard reads says so; it cannot find the other names (they may be anywhere on the file system), so such a write is refused whatever they are. The file
    a cp into a directory writes (DIR/NAME) is read too, and so is each file a glob in the target matches, and for a copy into a directory that is there
    (cp, ditto, rsync) each file it writes below it: a source's own name there, and for a recursive copy every file of the source tree that the
    directory's tree holds too (copied_over). A command that only removes or replaces the
    name, or makes a new file (NAME_ONLY; git but the file its --output names; rsync but with --inplace or --append; cp --remove-destination), is left: the
    other names keep the file. Of a cp only the destination is: a source (cp -t DIR SRC, whose SRC write_targets names) is read, not written."""
    if what in NAME_ONLY or (what.startswith("git ") and not what.endswith(" --output")):
        return None
    if what == "rsync" and not any(t == "--inplace" or t.startswith("--append") for t in rest):
        return None                                          # rsync writes a new file and renames it over the name
    if what in ("cp", "ditto"):
        if "--remove-destination" in rest:
            return None
        dirs, sources = move_places(rest)
        if not dirs and not sources:                         # cp -T SRC DEST: DEST is the file written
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
        dirs, sources = copy_places(what, [t for t in rest if not t.startswith("--del")], here)   # rsync --delete removes what the sources lack (copy_places
        if any(dest == d or dest in brace_expand(d) for d in dirs):                              # reads its sources as "" for that) and writes what they hold
            words = []
            for s in sources:                                # each source as the shell makes it: the values the line gives a variable, braces, a glob
                for w in with_assigned(s, assigned):
                    for b in brace_expand(w):
                        tick()
                        if ("$" in b or "`" in b) and os.listdir(full):          # into an empty directory nothing is written over
                            return OwnReason("%s on %s copies a source that a variable or a substitution builds (%s) over a directory that is there, whose files "
                                             "the guard cannot match to it to read each for a second name (a hard link); write the source out" % (what, dest, s))
                        words += glob_words(b, here) if has_glob(b) else [b]
            pairs = [(resolve(here, s), full if os.path.basename(s) == "." else os.path.join(full, os.path.basename(s.rstrip("/"))))   # SRC/. (more entries than
                     for s in words if os.path.basename(s.rstrip("/")) not in ("", "..")]                                 # COPY_CONTENTS) merges SRC into the directory
            return copied_over(what, dest, pairs, copies_tree(what, rest), follows_links(what, rest))
    return None



def copies_tree(what, rest):
    """True when the copy what (cp, ditto, rsync) with the words rest copies a directory with what it holds: cp -r, -R, -a (--recursive, --archive, in a
    cluster too), rsync -r or -a; ditto always."""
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
                if c in value:                                   # the rest of the word is the value (cp -tDIR, rsync -essh)
                    break
    return False


def follows_links(what, rest):
    """True when the copy what with the words rest copies what a symbolic link below a source names, not the link: cp -L, --dereference; rsync -L,
    --copy-links, -k, --copy-dirlinks, --copy-unsafe-links (in a cluster too)."""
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
    """The reason a copy writes into an existing regular file with more than one name below the directory dest it copies into, or None (hard_linked). pairs:
    (the source, the path it is copied to) of each source; a source that is no directory is written to that path, and with tree (a recursive copy) a
    directory is walked beside the directory it is copied over: each entry of the source is copied to the entry of the same name, so only where both
    trees have a directory is the walk carried on, and a copy into a new directory reads nothing. A symbolic link below a source is copied as a link, but
    with follow (follows_links) as what it names, so a link to a directory is walked as that directory (a source named on the line is read where it leads
    either way). Past HARDLINK_WALK entries read the copy is refused; that bound ends a walk through a cycle of links too."""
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
    """The reason a write into path lands in an existing regular file that has more than one name (a hard link), or None (hard_linked; the file tools, whose
    path a symbolic link may stand in: os.stat follows it)."""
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
    """(sources, directories, made) of ln: the words it links to, the directories the link may be made in (a relative source is read from there, as the link
    is), and of those the ones it makes the link in under the source's own name. With -t DIR (also -tDIR, a cluster such as -st DIR, --target-directory) the
    link is DIR/NAME; with the last operand a directory, or a word that ends in /, it is that directory and NAME, and (as for -n over a link to a directory,
    or a name that is no directory) the directory the last operand is in; with -T, the last operand itself; with one operand, NAME where the shell is. Every
    operand but the last, and every operand with -t, is a source."""
    targeted = any(t in ("-t", "--target-directory") or t.startswith("--target-directory=") for t in rest)
    dirs, sources = move_places(rest)
    tdirs = [v for k in range(len(rest)) for v in (option_value(rest, k, ("--target-directory", "-t")), cluster_value(rest, k, "t")) if v is not None]
    if tdirs:
        targeted = True
    links = list(dict.fromkeys((args if targeted else args[:-1]) + sources))
    if not args:
        return links, [real_dir(here)], []
    if not tdirs and len(args) == 1 and not (dirs == [] and sources == []):
        return args, [real_dir(here)], [real_dir(here)]   # ln -s SRC: the link is SRC's name where the shell is
    homes, made = [os.path.dirname(resolve(here, args[-1]))], []
    for d in tdirs or ([args[-1]] if dirs else []):
        full = resolve(here, d)
        if tdirs or d.endswith("/") or os.path.isdir(full):
            homes.append(full)
            made.append(full)
    return links, list(dict.fromkeys(homes)), made


def move_places(rest):
    """(directories, sources) of an mv command: the words of -t DIR, --target-directory=DIR (the sources are then every other operand), else the last operand
    (the sources are the rest); ([], []) for -T, which makes the source the destination itself."""
    dirs, drop = [], set()
    if any(t == "--no-target-directory" or re.match(r"^-[A-Za-z]*T", t) for t in rest):
        return [], []                                            # -T renames the source to DIR itself: nothing is "moved into" it
    for k, t in enumerate(rest):
        v = option_value(rest, k, ("--target-directory", "-t"))
        v = cluster_value(rest, k, "t") if v is None else v
        if v is not None:
            dirs.append(v)
            m = re.match(r"^-[A-Za-z0-9]*?t(.*)$", t)
            if k + 1 < len(rest) and (t == "--target-directory" or m and not m.group(1)):
                drop.add(k + 1)                                  # the value is the next word, not an operand to move
    args = operands([t for k, t in enumerate(rest) if k not in drop])
    return (dirs, args) if dirs else (args[-1:], args[:-1])


COPY_CONTENTS = 1000                                         # the entries of a source directory whose content a copy merges (SRC/.) that are judged one by one; a larger one takes the directory's place


def copy_places(prog, rest, here):
    """(directories, sources) of an mv or a copy (cp, install, rsync, ditto), as move_places reads them. A source whose content a copy merges into the directory
    (SRC/. or ., a source of rsync that ends in /, a directory ditto copies, the directory cp or install -T copies) stands for the entries it holds (copy_contents),
    each copied under its own name. rsync with a --del option removes what the source does not hold, and a file copied with -T takes the place of the directory:
    their source is "", which fits nowhere (fits_beside). rsync has
    no -t DIR (its -t keeps times) and no -T DIR of that sense: its last operand is the directory. mv -T is move_places' ([], [])."""
    args = operands(rest)
    if prog == "rsync":
        if any(t.startswith("--del") for t in rest):
            return args[-1:], [""] if args[:-1] else []
        dirs, sources = args[-1:], [a + "." if a.endswith("/") else a for a in args[:-1]]
    elif prog == "ditto":
        dirs, sources = args[-1:], [a.rstrip("/") + "/." if os.path.isdir(resolve(here, a)) else a for a in args[:-1]]
    elif prog != "mv" and any(t == "--no-target-directory" or re.match(r"^-[A-Za-z]*T", t) for t in rest):
        dirs, sources = args[-1:], [a.rstrip("/") + "/." if os.path.isdir(resolve(here, a)) else "" for a in args[:-1]]   # a file takes the directory's place
    else:
        dirs, sources = move_places(rest)
    return dirs, sources if prog == "mv" else [c for a in sources for c in copy_contents(a, here)]


def copy_contents(word, here):
    """The sources a copy of the word stands for: the word itself, or for SRC/. and . the entries of SRC (SRC/NAME each), whose names are the ones made in the
    directory; none when SRC is not there or cannot be read (the copy copies nothing), the word as it is (a name that fits nowhere) when SRC holds more than
    COPY_CONTENTS entries, and under --managed when it cannot be read (the line may make it first)."""
    if os.path.basename(word) != ".":
        return [word]
    try:
        names = os.listdir(resolve(here, word))
    except OSError:
        return [word] if MANAGED[0] else []
    return [os.path.join(word[:-1], n) for n in names] if len(names) <= COPY_CONTENTS else [word]


def copy_over(prog, rest, one, here):
    """True when the word one is the directory a copy (cp, install, rsync, ditto) copies into or over, not one of its sources (cp -t DIR SRC names SRC last)."""
    dirs, sources = copy_places(prog, rest, here)
    return bool(sources) and any(one in brace_expand(d) for d in dirs)


def fits_beside(moves, one, full, here, taken):
    """True when the word `one` (the real path full), which is above a place the guard keeps (a protected location, the run directory), is only the directory an
    mv moves things into: it is a directory and no source is, holds or takes the place of that place (taken(path) says so), nor has a name the guard cannot
    read (it could be the child). Moving a file into /tmp does not change /tmp/x/conf/credentials; moving a directory over it, or a file named like it, does."""
    dirs, sources = moves
    if not sources or not os.path.isdir(full) or not any(one in brace_expand(d) for d in dirs):
        return False
    for s in sources:
        name = os.path.basename(s.rstrip("/"))
        if name in ("", ".", "..") or re.search(r"[$`*?\[{~\\]", name) or extglob_as_glob(name) != name or taken(resolve(here, s)) or taken(os.path.join(full, name)):
            return False
    return True


def tar_targets(rest):
    """What a tar command writes: every operand when it extracts or appends (it may write anywhere it is told, -C
    included), only the archive (-f, --file) when it creates or lists, so reading a protected directory into an
    archive stays allowed."""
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


# --- HOOK PROTOCOL: how a runtime's hook hands a call over and how it is told no. Data, not code: the decisions above and in judge()
# see only a Call. The data has the keys of a definition's barrier.hook (the provider schema):
#   input          "json-stdin": the hook's input is one JSON document on standard input
#   tool_pointer   JSON pointer to the name of the tool; command_pointer: to the shell command; cwd_pointer: to the working directory
#   path_pointers  the pointers to the path a tool names, tried in order and the first that is set is used: a list for every tool, or
#                  a map of a kind to its list (a search tool without its own list uses the one of read)
#   tool_names     kind -> tool names. shell: runs a command; write: changes the file it names; read: reads the file it names; search:
#                  reads like read and also reaches the directory it names. A call that names no tool is a shell command; a tool in
#                  no list is not judged, unless its name has the form of the runtime's MCP tool names (mcp_refusal below)
#   glob_pointers  optional: tool name -> the pointers to a glob pattern the tool expands below its path (a read or search tool): the directory the
#                  pattern starts in (pattern_dir) is joined to the path, and an absolute pattern is its own path
#   deny           how a refusal is given back: {"exit": N, "stream": "stderr"|"stdout"} prints the reason there, or {"exit": 0,
#                  "stdout": {...}} prints that JSON with "{reason}" replaced in every string; allow: {"exit": N}, the answer to a call that passes
# The data must be complete: tool_names.shell is listed, and every kind that lists a tool has a pointer for its path (hook_problem).
# The text of a refusal belongs to the decisions: the protocol only carries it.

Call = collections.namedtuple("Call", "kind name command path cwd")    # kind: shell, write, read, search or None; name: the runtime's name of the tool
KINDS = ("shell", "write", "read", "search")


def pointer(doc, ptr):
    """The value a JSON pointer names in doc, or None where it is missing, null or empty on the way. A step into a value that is neither
    an object nor a list is an error (the caller ends it as a refusal), so a tool_input of the wrong type is not read as "nothing"."""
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
    """The neutral Call a hook's JSON stands for."""
    if not isinstance(data, dict):
        raise TypeError("the hook's input is not a JSON object")
    name = pointer(data, hook["tool_pointer"])
    command = pointer(data, hook["command_pointer"]) or ""        # read for every call: a tool_input that cannot be read is an error
    kind = kind_of(hook, name)
    path = next((v for v in (pointer(data, p) for p in path_pointers(hook, kind)) if v), "")
    for gp in (hook.get("glob_pointers") or {}).get(name) or () if kind in ("read", "search") else ():
        pattern = pointer(data, gp)
        if pattern:
            if not isinstance(pattern, str) or not isinstance(path, str):
                raise TypeError("%s: a glob pattern is a string" % gp)
            path = pattern_reach(path, pattern)
            if path:
                # A read tool with a glob can walk a tree too. Keep refusing
                # a read that provides no starting path under the sandbox.
                kind = "search"
            break
    cwd = (pointer(data, hook["cwd_pointer"]) if hook.get("cwd_pointer") else None) or os.getcwd()
    return Call(kind, name, command if kind == "shell" else "", path, cwd)


GLOB_CHARS = re.compile(r"[*?\[\]{}()!+@]")                  # a character that may start a pattern in a glob (an extglob and a brace too)


class GlobTraversal(ValueError):
    """A glob can leave the tree rooted at its literal prefix."""


def pattern_dir(pattern):
    """The directory a glob pattern starts in: its literal part up to the last / before the first character that may be a pattern ("" for one that starts
    with a pattern, / for one at the root); a pattern with no such character is the path it names."""
    m = GLOB_CHARS.search(pattern)
    if not m:
        return pattern
    # A literal parent step is resolved with the starting path. After a
    # wildcard its reach depends on the matches (and links) the tool follows.
    if ".." in pattern[m.start():].split("/"):
        raise GlobTraversal
    literal = pattern[:m.start()]
    if "/" not in literal:
        return ""
    return literal[:literal.rindex("/")] or "/"


def pattern_reach(base, pattern):
    """The path a glob tool reaches with the pattern below base (an absolute pattern reaches its own root)."""
    root = pattern_dir(pattern)
    return os.path.join(base, root) if base else root


def fill(node, reason):
    """node with "{reason}" replaced by the reason in every string (JSON is built from the data, never by splicing text into it)."""
    if isinstance(node, str):
        return node.replace("{reason}", reason)
    if isinstance(node, list):
        return [fill(v, reason) for v in node]
    if isinstance(node, dict):
        return {k: fill(v, reason) for k, v in node.items()}
    return node


def refuse(hook, reason):
    """Give back a refusal in the hook's way; the exit status to end with."""
    if hook is None:  # No validated protocol to answer in.
        print(reason, file=sys.stderr)
        return 2
    deny = hook["deny"]
    if "stdout" in deny:
        print(json.dumps(fill(deny["stdout"], reason)))
    else:
        print(reason, file=sys.stdout if deny.get("stream") == "stdout" else sys.stderr)
    return deny["exit"]


# member_pointer and project_dir_env, both optional, are for --managed alone (lib/managed_member.py). agent_pointer, optional too, is for every hook (lib/run_owner.py).

HOOK_KEYS = ("input", "tool_pointer", "command_pointer", "cwd_pointer", "path_pointers", "tool_names", "glob_pointers", "member_pointer", "agent_pointer", "project_dir_env", "deny", "allow")


class HookError(Exception):
    """The hook protocol of a provider cannot be used."""


def _provider():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import provider                                       # here, not at the top: an import failure is then a refusal (see main)
    return provider


def _is_pointer(v):
    return isinstance(v, str) and v.startswith("/") and len(v) > 1


def _is_exit(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255


def hook_problem(h):
    """What is wrong with hook protocol data (the barrier.hook of a definition), or None. A guard that misreads a call would pass it, so
    data that does not say everything the guard reads, or says more, is not used."""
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
    # Complete, not only well formed: data that names a tool but not what to read from it would pass its calls unjudged (a write tool with
    # no path pointers names no path, so the write is allowed; a hook with no shell tool judges no command).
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
    # A refusal must be something the runtime can tell from a pass. The stream form gives the reason on a stream and nothing else, so its exit is
    # the only sign: the same exit as an allow is a refusal that every runtime reads as a pass. The stdout form is told by the JSON it prints, so that
    # JSON must be an object that carries the reason (a bare {} or one with no "{reason}" says nothing a runtime reads as a denial).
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
    """Return the validated hook and its definition so even MCP errors can use the hook's denial."""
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
    """The usable hook protocol of a local provider, for member rendering."""
    hook, doc = provider_hook(name)
    provider_mcp(hook, doc)
    return hook


# --- MCP TOOLS: a member calls only the tools its role's tool packs give it
#
# A tool in none of the lists of the hook protocol whose name has the form of the runtime's MCP tool names (resources.mcp of its definition:
# permission_rule and name_key; DEFAULT_MCP below: mcp__{server}__{tool} with every character other than a letter, a digit, _ and - written as _) is a
# call of an MCP tool, and so is one whose name starts as those names do without having their form (mcp__kb: packs_mcp.is_claimed), which no pack
# gives. It is judged by the policy the tool packs of the role give that tool (lib/packs_mcp.py, which has the rules): refused when the
# tool is in no tool pack linked to the role, when its pack is missing, changed since its approval or fails its review, when its policy is always_ask
# (it waits for a person and a member runs unattended), when two tools of the role get the same name, and, under the read-only class, when it is not a
# declared read (always_allow, no write-like name and, where the pack was approved with the server's tool listing, readOnlyHint true).
# The role is the one of the run: the run the member mark names (QARGI_MEMBER_RUN) or the nearest run directory above the call's directory, and of
# that run the project and the role the lead's registry records (never a file of the run directory). An MCP call names no path, so a member a session
# starts in a directory outside the run has no run to be found by: its hook command then says whose member it is, `--project P --roles a,b` (written
# in every member's file when the member is added or refreshed; the member's file is protected), and the call must be allowed for every one of
# those roles, each held to its class, since the guard cannot tell which of them the task is. With neither a run nor a hook command that names the
# member the call is refused. Nothing of this reads a shell command.

def checked_mcp(hook, mcp):
    """Validate the names the hook must leave to pack authorization."""
    import packs_mcp
    # An unusable form would leave MCP calls unclaimed. A tool classified
    # by the hook would bypass pack authorization even with a valid form.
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
        # The shipped default requires MCP names. Keep only the protocol to refuse every call.
        return None, hook, None
    return doc["provider"], hook, names


try:
    DEFAULT_RUNTIME, DEFAULT_HOOK, DEFAULT_MCP = shipped_defaults()
except Exception:
    # The dispatcher imports this module. Refuse at the common entry point.
    DEFAULT_RUNTIME, DEFAULT_HOOK, DEFAULT_MCP = None, None, None

_MCP = [DEFAULT_MCP]                                         # the MCP names of the runtime whose hook this is (main sets it for --provider NAME; None: the runtime has none, and no call is an MCP call)
MEMBER = {"project": "", "roles": ()}                         # whose member the hook command says this is (--project P --roles a,b)
MANAGED = [False]                                            # --managed: the member is found from the hook's input (lib/managed_member.py)
MEMBER_PROJECT = re.compile(r"[a-z][a-z0-9]{0,23}\Z")                 # a project name (valid_project of lib/lib.sh)
MEMBER_ROLE = re.compile(r"[a-z][a-z0-9-]*\Z")
MCP_NOTE = "Say in your report what you needed the tool for; the lead decides which tools a role is given"


class McpReason(MarshalReason):
    """A refusal of an MCP tool call: decide_call() ends it with MCP_NOTE."""


def read_member(argv):
    """(project, roles) the hook command line names with --project P --roles a,b: ("", ()) when it names neither, None when one is missing, has no value
    or is not a project name and a list of role names (the caller refuses every call: the member's file must be rendered again)."""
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
    """The line of the lead's registry for the run directory (the last one that names it), or None: what the lead recorded when it prepared the run, the
    project and the role among it. The run's own files are not read for them: a member can write in the run directory."""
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
    """The reason a call of an MCP tool is refused, or None (also for a call that is no MCP tool's)."""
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


# --- MEMBER SANDBOX: a shell call runs inside `qargi __box RUN` (lib/member_box.py), which starts it in the member's view (lib/member_sandbox.py)
#
# The requirement is read from the answers of the project at every call (the member file holds no copy that could go stale): required unless the owner's
# record models.accept_no_sandbox.local.RUNTIME (lib/gated_answers.py sandbox_acceptances: exactly {by, at, reason}) is there for the runtime of this hook,
# and then only for a member of the write class. The envelope is one anchored pattern, no parser: the shell runs the program at TOOL/bin/qargi with its
# standard input from the quoted heredoc, so nothing of the body is expanded or run outside the box, and the body ends at the one line that equals the tag.

_RUNTIME = [DEFAULT_RUNTIME]                                  # the runtime of this hook (main sets it for --provider NAME): the key of the owner's acceptance
BOX_TAG = r"QARGI_BOX[A-Za-z0-9_]{0,32}"
BOX_RUN = r"(/[A-Za-z0-9._/-]+)"
PLAIN_PATH = re.compile(BOX_RUN + r"\Z")                    # a path the shell reads as one word, unquoted
Need = collections.namedtuple("Need", "required project run row")   # run: the run the call is made in (the member mark or the cwd), row: its registry line


class SandboxUnread(Exception):
    """The guard cannot read whether the member sandbox holds the call: the message says why."""


def box_tool():
    """Keep __box on the checkout that selected the run registry."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths as P
    # Without overrides a different recorded installation would read live
    # state, while this checkout prepared the run in its own .qargi.
    if not P.explicit():
        return P.tool_root()
    return P.installed_tool_root() or P.tool_root()


def box_line(tool, run):
    return "%s/bin/qargi __box %s <<'QARGI_BOX'" % (tool, run or "RUN")


def box_pattern(tool):
    return re.compile(r"\A" + re.escape(tool) + r"/bin/qargi __box " + BOX_RUN + r" <<'(" + BOX_TAG + r")'\n(?P<body>.*)\n\2\n?\Z", re.DOTALL)


def sandbox_acceptance(project):
    """The owner's acceptance of running members of the project unboxed on this runtime ({by, at, reason}), or None. SandboxUnread when the answers cannot be read."""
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
    """The run the call is made in: the one the member mark names, else the nearest run directory above the call's directory, or None."""
    mark = os.environ.get(MEMBER_MARK)
    if mark and is_run(os.path.realpath(mark)):
        return os.path.realpath(mark)
    return run_dir(call.cwd) if call.cwd else None


HOOK_WITHOUT_PROJECT = ("qargi guard: the hook command names no project (--project P --roles a,b) and this call is made in a member's run (%s is set), so "
                        "the guard cannot tell whether the member sandbox holds the member; refusing every call until the member is refreshed "
                        "(qargi agent refresh NAME --project P), which writes its project and roles into the hook command." % MEMBER_MARK)


def sandbox_need(call):
    """Whether the member sandbox holds the call, and the project it is read from (Need). The project is the hook command's (then a call that finds no
    run has none to fall back on: enveloped and file_refusal refuse it), else the one the lead's registry records for the run the call is made in. With
    neither the call is judged as before (required False, project ""): only an older member file names no project, and main() refuses every call of
    one made in a member's run (HOOK_WITHOUT_PROJECT)."""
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
    """The lead's registry line for RUN as `qargi __box RUN` reads it (lib/member_box.py): the last line of $QARGI_STATE/local-runs.jsonl whose run is the
    same directory, and only when it names the run as written. None otherwise (also for a registry that is a link or cannot be read)."""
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
    """The reason the member may not work in the run (its registry line row), or None: the run must be open, of the project the sandbox is read from, of one
    of the member's roles, not of the write class for a read-only member, and the run the call is made in when there is one."""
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
    """The refusal of a shell call under the sandbox, of the family code (member-box-envelope, or member-box-run for a run the member may not work in):
    why, and the exact envelope to use instead."""
    held = ("the member sandbox holds the members of project %s" % need.project) if need.project else "this is an envelope of the member sandbox"
    return with_code(code, "qargi guard: %s, and %s, so a shell command runs only inside its envelope: the line %s, the command on the lines after it, and a last "
                           "line QARGI_BOX (the BOX: line of your CARD; RUN is the run directory of your task block)." % (why, held, box_line(tool, need.run if need.run else None)))


def enveloped(call, need):
    """(refusal, body call): the refusal of a shell call under the sandbox, or the call the envelope's body stands for (judged as the command, in the clone);
    (None, None) when the command is no envelope and the sandbox does not hold it."""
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
    """The refusal of a file tool's call under the sandbox, or None: the path, resolved as the rules resolve it, must be one the box of the member's run shows
    (written: one it binds writable). The run is the one the call is made in, else the run the path lies in or whose TMP it is."""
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
    # Keep only matches of the latest row per resolved run. A later row
    # can move or release a TMP, so it must also retire an earlier match.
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
        # Even a missing command RUN, or one stripped of its markers,
        # stays reserved. It can deny a path but cannot supply a box.
        if contains or (search and tmp and inside(tmp, full)) or (touches_run and ("command_request" in row or run_like(path))):
            targets[path] = (row, contains)
    # An external TMP can survive RUN until cleanup. It can deny access
    # even inside another run's view or for an accepted writer. Only a live
    # run containing the target (never a search descendant) can supply a box.
    for target, (row, contains) in targets.items():
        tick()
        if contains and not run and is_run(target):
            run = target
        if need.required and target == run:
            continue  # box_run_refusal checks this run below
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
    """Under --managed the member is found by its name, and a call made in a run the lead gave to another one is refused: the refusal, or None."""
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
    """A managed hook may run the guard without the environment the member's shell has. A command outside the envelope that expands a variable missing here, which
    the command does not surely set itself, is refused: with the value the guard might have refused the path."""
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


# The id of the agent that makes the call, "" when the hook's input has none that can be one, None when the runtime's definition does not say where it is.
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
    """The runs of the lead's registry that a call which passed every other rule works in: the one it is made in, the one its envelope names and the one its path
    lies in, for a search also those inside its path. Under the sandbox a file call made in a run is held to that run's box, whatever its path lies in (file_refusal)."""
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
    """The refusal of a call in a run of another agent, or None. The last rule of all: it ties the agent to the run, which a call refused anyway must not do."""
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
    """Forget what was read from the files and the environment: a call is judged from one reading of them (a hook is one call; a test judges many)."""
    _BRACE_WORK[0] = 0
    _HOLD[0] = HOLD_DIRS
    _QUOTED_LEAD[0] = False
    for cache in (_RESOURCE_DIRS, _ROOTS, _KEY_DIRS, _SEALED, _STATE):          # read from the library, the environment and the state: a judge that outlives one call must not keep them
        cache.clear()
    for f in (line_assignments, real_dir, resolve, run_like, in_a_clone, run_dir, protected, key_named, ability_of, run_class, brace_expand, run_tmps, tmp_run, pass_writes,
              command_program, program_effects):
        f.cache_clear()


def raw_refusal(command):
    """The refusal of a command the guard does not read at all (a NUL byte in it, or more than MAX_COMMAND characters), or None."""
    if "\0" in command:
        return "qargi guard: a NUL byte in a command cuts it short for the shell and hides the rest from this check, so it is not available to an agent. Write the text without it."
    if len(command) > MAX_COMMAND:
        return ("qargi guard: a command of more than %d characters cannot be checked in the time the hook has, so it is not available to an agent. "
                "Write the text to a file with the Write tool, or run it in parts." % MAX_COMMAND)
    return None


def judge(call):
    """The refusal (a sentence for the member, ending in what to do instead) a Call earns, or None. The neutral core."""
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
    raw = sys.stdin.buffer.read()                         # bytes, so that text the guard cannot decode is told from text that is no JSON
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return refuse(hook, "qargi guard: the input is not valid UTF-8, so the guard cannot read the call; refusing it.")
    try:
        data = json.loads(text)
    except ValueError as e:
        # empty or cut-off input (a hook killed or truncated on the way, a runtime that sent nothing) is a call the guard cannot read, not a call to let through:
        # the hook is only ever run on a tool call, and every protocol it supports sends JSON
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
    if MANAGED[0] and not AGENT[0]:                       # a session started as an agent has the member's name and no id: nothing keeps it apart from the others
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
            # With broken defaults, report the policy failure below. Only
            # a validated explicit hook can supply its denial protocol.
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
    except Unreadable as e:                               # a run file the guard decides on cannot be read: the message names it
        return refuse(hook, "qargi guard: %s." % e)
    except Exception as e:                                # fail closed: a guard that cannot decide refuses
        return refuse(hook, "qargi guard: internal error (%s: %s); refusing the call because the guard could not check it."
                      % (type(e).__name__, e))


if __name__ == "__main__":
    sys.exit(main())
