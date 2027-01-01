# Members

See also [The local member sandbox](member-sandbox.md), [Choosing models](models.md), [Providers and runtimes](providers.md), [Sending tasks to a second runtime](several-runtimes.md), [Codex as lead and as member](codex.md) and [Verification and retries](verification-lifecycle.md).

qargi ships one neutral member definition (`agents/member.json` and its prompt
`agents/member.body.md`) and installs none: you create the members with `qargi agent add`, which
renders it through the project's local runtime. The render is kept in the configuration directory
(`~/.qargi/config/agents/PROJECT/NAME.EXT`, beside `agents.json` and outside every repository) and
written from there to the runtime's agents location, so a checkout that is cleaned or cloned afresh
gets its members back with `qargi agent refresh NAME --project P`; `agent list` names that command
beside a member that is `MISSING`, `STALE` or `DRIFT`. The runtime's definition says how (`renderers.agent`)
and which of its own tools the neutral names (shell, read, edit, write, search, monitor, skill, ...)
become. On `claude-code` a new member is available in the sessions started after it is added. A runtime that keeps no
member files has no `agent add`: a project on `codex` runs each task with `qargi local prepare` and `qargi local run`
([Codex as lead and as member](codex.md#a-complete-local-run)).

## User-level copies and worktrees

A member lives in its project (`qargi agent list` shows the file), and qargi writes nothing to the runtime's user-level agents directory
(for Claude Code `~/.claude/agents`). A file there that bears a member's name was left by the old flat registry or put there by hand, and the
runtime may load it in a session that has no project agents of its own, a git worktree of the project for one: such a copy can drift from the
member file (an older model, an older guard matcher) without anyone seeing it. Two commands say so, read only and from the runtime's own
definition (`resources.agents.user_dir`), never from a path fixed in qargi:

- `qargi agent list` prints, on standard error after the table, a `qargi: warning:` line for each such file: the file, whether it is equal to or
  differs from the member file of each project that holds the member, and the two ways out, which you run yourself: back it up and refresh it
  from the member file (`cp -p FILE FILE.bak && cp MEMBERFILE FILE`), or move it aside (`mv FILE FILE.bak`). `qargi doctor` has the same as
  its check `user-agents` (every project's members, with `fix:` lines).
- `qargi agent list` also prints a warning for a linked git worktree of a project, when the runtime loads agents per project
  (`resources.agents.project_dir`, for Claude Code `.claude/agents`) and the worktree has no such directory: a session started there loads none
  of the project's members. It says what to do (link the agents inside the worktree with `qargi project link P --resource agents` for a runtime
  that links its agents, else copy the member files there or start the session in the checkout) and changes nothing.

## The tools a member has

For Claude Code a member may call `Bash`, `Read`, `Edit`, `Write`,
`Grep`, `Glob`, `Monitor`, `TaskStop`, `ToolSearch` and `Skill`, and the MCP tools of the tool packs its roles are given (below); every call of `Bash`, `Monitor`, `Edit`, `Write`, `NotebookEdit`, `Read`, `Grep` and `Glob`, and of every MCP tool (`mcp__.*`), passes `qargi __guard`
(a runtime states its own hook protocol, or has
none). A read-only run needs its declared barrier or your acceptance as well as the member sandbox.
A `Monitor` command is judged exactly as a `Bash` command is, and a `Glob` call as a
search of the directory its pattern starts in (the hook data's `glob_pointers`); `TaskStop`,
`ToolSearch` and `Skill` are not hooked, since they run no command and change no file.

If the guard cannot load the shipped member policy, it refuses every call. A valid hook selected with `--provider` determines the denial status and output format. With no usable protocol the guard writes the reason to standard error and exits 2.

### MCP tools

A member has no MCP tool unless a tool pack reaches one of its roles (`qargi tool link`, see
[Skills and tools in a local Claude Code session](../skills-tools-and-memory/local-session.md)). `qargi agent add` and
`agent refresh` write into the member's tool list the tools of those packs, under the names the runtime gives them
(for Claude Code `mcp__SERVER__TOOL`, with every character of a name other than a letter, a digit, `_` and `-` written
as `_`: the tool `platform.list_items` of the pack `kb` is `mcp__kb__platform_list_items`). A tool that is `always_ask`
is left out, since a member runs unattended, and a member of read-only roles alone gets only the declared reads. The
member is `STALE` after a link, an unlink or a seal changes those packs, and `agent refresh` renders it again.

The guard judges every call of an MCP tool by the policy the packs of the role give that tool. It refuses

- a tool that is in no tool pack linked to the role, in every run;
- a tool whose pack is missing from the library, changed since you approved it or fails its review;
- an `always_ask` tool: it waits for a person, and a member runs unattended;
- a name that stands for two tools of the role (`a.b` and `a_b` of one server are written the same way);
- in a read-only run (review), every tool that is not a declared read: `always_allow`, a name that is not write-like and,
  when the pack was approved with the server's tool listing (`qargi tool import|seal --tool-list FILE`), `readOnlyHint: true` there.

The role is the one of the run, as the lead's registry of local runs records it. An MCP call names no path, so the
guard finds the run from the directory the call is made in; a member that a session starts works in the session's
directory, outside its run, and for that case the hook command of every member names its project and roles
(`qargi __guard --project P --roles build,review`): the call must then be allowed for every one of those roles, each held
to its class. The guard also reads from that project whether the member sandbox holds the member, and then refuses a
shell or file-tool call that finds no run of the project. A member file rendered before the hook command named the
project shows `STALE` in `qargi agent list`; refresh it (`qargi agent refresh NAME --project P`). Until then its guard
refuses every call made with the member mark (`QARGI_MEMBER_RUN`, which `qargi local run` sets), and holds a call to the
sandbox only when the call is made in a run. A member that serves a read-only role beside write roles therefore calls only declared reads unless the
guard finds its run; give a member that needs a write tool the write roles alone.

## What the guard refuses

The guard refuses `git push`, `git send-email`, `git imap-send`, `gh`,
`ssh`, `scp`, `sftp` and changes to a git remote; it refuses `git cvsexportcommit`, `git daemon`, `git instaweb` and
`git p4 submit` as it refuses a push. A git write is judged at the place it changes: `-C DIR`,
`--work-tree DIR` and `--git-dir DIR` (or `GIT_WORK_TREE`, `GIT_DIR` in front of the command; also `GIT_INDEX_FILE`,
`GIT_OBJECT_DIRECTORY` and `GIT_COMMON_DIR` there) name it, and a top-level `--bare` names the directory it is read in
when `git init` has no DIR or when an option the guard does not know may have taken the DIR. The guard reads one
command at a time, so it refuses to `export` (or `declare -x`, `readonly`) `GIT_DIR`, `GIT_WORK_TREE`,
`GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY` or `GIT_COMMON_DIR`, and a `git -c` or `git config` of `core.worktree`: give
the place to the command. The guard reads the text of a command and is a best-effort check, not a sandbox.

A command line that a program hands a shell is judged as the string of `sh -c` is: the value of an option such as
`split --filter`, `tar -I` or `--to-command` (and `I` or `F` in the old-style first word, `tar xIf PROG a.tar`), `PAGER`,
`EDITOR`, `VISUAL`, `BROWSER`, `GIT_PAGER`, `GIT_EDITOR`, `GIT_SSH_COMMAND` and `PROMPT_COMMAND` set in front of a
program or with `export`, `BASH_ENV` and `ENV` (the file a starting shell sources), the value of an `alias`,
`less +!CMD`, the words `parallel` joins with the values of its sources put in (with no command each value is the
command; a value that its input or a file gives is read as a variable the line does not set, and refused where it is
the command, in a shell's string, or where an interpreter such as `sed` or `perl` reads its options, its program or
its script; after the `--` that ends the options of a program and script written out it is a file name, so
`parallel sed -n 1p -- {} :::: list` runs; the replacement strings `--plus`, `--rpl` and the like define are refused), and the `-c` string of a shell behind `xargs -I` with each line the
command shows on its input in place of the replacement string. More than 256 combinations of `parallel`'s values, or
more than 200 distinct replacement values (input lines, a repeated line counted once) into `xargs -I`, are refused
rather than read in part.

A program handed to an interpreter as text (`perl -e`, `ruby -e`, `python -c`, an `awk` program, a `sed` script) is
read for the commands it runs (`system`, backticks, a pipe, `subprocess`, awk's `system()` and `|`, sed's `e`), each
judged in the same way (a command the program writes into, such as awk's `print | "sh"`, as one fed by text the guard
cannot read, so a shell there is refused), and for the files it writes or removes (`open` for writing, `unlink`, `shutil`, awk's
`print > FILE`, sed's `w`), each judged as the shell command that does the same. When such a command or file is not
written out in the program (a variable, an interpolated string, code the program builds), the program is refused; a
program that runs and writes nothing, such as `awk '{print $1}'`, is not.

It also makes review read-only as a
rule rather than a missing tool: a member that only reviews names its class in the hook
command of its definition, and `qargi local prepare --role review` records the role
(as `RUN/ability`) for a member that serves several roles (the guard refuses any
write to that record). Under review the guard refuses an edit outside the run's output
directory and a Bash command that writes into the clone. So one definition
serves every role; what a role does comes from its role text and the contract, not
from the definition.

Whatever the role,
the guard also refuses a member the verbs that change a skill (`qargi skill|tool new`,
`import`, `seal`, `remove`, `link`, `unlink`, `enable`, `disable`, `qargi discover
install`, `qargi packs apply`), the verbs that change a runtime (`qargi provider new|import|seal|remove|enable|disable|attest|accept`),
link a work tree (`qargi project link|unlink`, `qargi packs link|unlink`) or start a command runtime (`qargi local run`),
and any write in the pack library, in `credentials/` or `install.json` of the
configuration directory (not the rest of it), under `state/render`, and in the skills and agents
directories the runtimes declare, outside its clone (for Claude Code `~/.claude/skills`, `.claude/skills`,
`~/.claude/agents` and `~/.claude/plugins`); the `skills/` and `.claude/skills` directories of the repository in
the member's clone stay writable, since they are the work product.

## Where only managed hooks run

Some settings let only the hooks of managed settings run. For Claude Code these are `allowManagedHooksOnly` and `strictPluginOnlyCustomization`
(`true`, or a list with `hooks`) in the managed settings, and `disableAllHooks` in the user's, the project's or the local settings. The hook in a member's own
file then does not run, and nothing in the session says so: the member can run a bare shell command, outside the sandbox. `qargi doctor` shows
this as a warning in its row `managed-hooks`. `disableAllHooks` in the managed settings stops the managed hooks as well, so nothing holds a member there.
The row counts a setting that is on in any of the places, the worktrees of a project's repository included. A main work tree that git does not name (a separate git directory) makes the row `unknown`; so does a worktree that git lists and doctor cannot look at: `git worktree prune` when it was deleted, `git worktree repair PATH` when it was moved. It cannot see a start with `--settings`, `--safe-mode` or `--bare`, nor a folder that is not trusted, where a project member's hook does not run either.

On such a host a managed hook has to pass the members' calls on. Match every tool, and for each call whose input has `agent_type`:

1. run `qargi __guard --managed` by the absolute path of the installed qargi, for another runtime than Claude Code with `--provider NAME`; no other option is taken;
2. give it the hook's input unchanged on standard input, and an environment the hook makes itself (below);
3. return its exit status and its output, and treat every status but 0, and any failure to run it, as a refusal. The hook needs `onFailure: "block"` and a timeout of at least 20 seconds: the guard may take 5 seconds to judge the call and 5 more to read its variables, besides the start of python. A hook stopped at its timeout refuses the call too, but the member then sees a timeout in place of the reason.

A settings file can put variables into the environment of the hook, so the hook starts from an empty one. The guard reads these for its decision:

| Variable | What the guard takes from it | What the hook does |
|---|---|---|
| `CLAUDE_PROJECT_DIR` | the directory the session was started in, which decides the project | passes on what the client gave it |
| `HOME`, and `QARGI_HOME`, `QARGI_CONF`, `QARGI_STATE` where set | where the registry, the answers and the runs are | sets them itself; refuses when the client's differ |
| `CLAUDE_CONFIG_DIR`, `XDG_CONFIG_HOME` | files of the lead that a member may not write | sets them itself; refuses when the client's differ |
| `PATH` | the `python3` that runs the guard | sets it itself |
| `BASH_ENV`, `CLAUDE_ENV_FILE` | a file the shell reads before each command, which a member may not write | refuses when one is set, or passes it on |
| `CDPATH` | that a `cd` can lead elsewhere than its text says | refuses when it is set, or passes it on |
| `QARGI_MEMBER_RUN` | the one run the call may be made in | refuses when it is set, or passes it on |
| `CHECK_RECORD_KEY`, `GATE_LEDGER`, `QARGI_AUTH`, `CODEX_HOME` | places of the lead's keys, records and logins outside the default ones, which no member may see | refuses when one is set, or passes it on |
| `XDG_RUNTIME_DIR` | the directory of the login's sockets, which no member may see | passes it on; it is set in every login, so refusing would stop every call |

A runtime pack in the library can name more variables of this kind in its definition (`home_env`, `user_dir_env`, `file_env`); treat those as `CODEX_HOME`.

A variable of the member's shell that the guard does not see could name a key or a record of the lead. Under `--managed` a command outside the envelope that expands such a variable is
therefore refused (`member-managed-variable`), unless the command surely gives it a value before: an assignment, `export NAME=VALUE`, `read`, `for` and the like, on a path that is always run or in the
same `&&` chain. A mention is not enough, nor is an assignment in a subshell, a pipeline or one branch of an `if`, nor a command that may fail and leave the old value: write `read -r A B < FILE || exit`.
A variable that the line only prints (`echo`, `test`, a commit message), and text that the shell does not expand (`awk '{print $NF}'`, a quoted heredoc), is free on a line that cannot pick it up again. That is a
line whose every command is one of a short list that neither runs nor opens what it is given: `echo`, `printf`, `test`, `:`, `true`, `false`, `cat`, `tee`, `nl`, `grep` (`egrep`, `fgrep`), `head`, `tail`, `cut`, `tr`, `sort`, `uniq`, `wc`,
`ls`, `cd`, `pwd`, `exit`, `mkdir`, `basename`, `dirname`, `seq`, `jq`, `rg`, `awk` (`gawk`, `mawk`) without `system`, `getline`, a pipe or a file of its own, `sed` with commands that print, delete and replace, and `git add`, `commit`, `tag`, `status`, `log`, `show` and `diff`, each
without an option that runs or reads a program or a list of files. The line may write one file, with its last command. `$_`, `${X@P}`, a name in arithmetic, a function, or any other command on the line, and the variable counts as used.
So does a printed variable on a line that uses the output of a substitution as anything but printed text (`echo $K | cat "$(cat)"`, `X=$(...)`): the value could come back as a word. Text that only holds a
`$NAME` is not expanded again, so it stays free there. Where a line needs both, put the test or the print in a call of its own: `[ -n "$CI" ]`, then the command.
`$TMPDIR`, `$USER` or `$OUT` in a path stays refused, since only the member's shell knows what they hold.

Otherwise the call is judged as the member's own hook command judges it. The project, the roles and the class come from the registry of members (`qargi agent list`), never from the hook:

- The name must be a registered member. The runtime's own agent types (`Explore`, `general-purpose`) are none, and nothing would confine them, so a session on such a host cannot use them.
- The input must also give the id of the agent (`agent_id`, refused as `member-agent-id`). The calls of an agent of the session carry it, those of the session itself do not; a session started as an agent (`claude --agent NAME`) carries the name without the id and is refused. The id ties the agent to [one run](#one-agent-one-run).
- The directory in `CLAUDE_PROJECT_DIR` must lie in the project of that member: in its `repo.path`, or in the directory qargi makes its worktrees in (`worktrees.root`). Of all registered projects
  the one that lies nearest around the directory counts, so of two nested repositories the inner one. This holds for a name that only one project has too: a session of another project may still run a member of that name after it was renamed or removed there.
  The runtime sets the variable for its hooks and a member's `cd` does not change it, while the `cwd` of a call follows the member. A session started anywhere else, for example in a worktree made by hand, is refused: start it in the repository.
- The records that decide this must be readable: the registry, the answers of every project and the roles of the member.
- A call made in a run of another project, of a role the member does not have or, for a read-only member, of the write class is refused as `member-box-run`.

A refusal has the code [`member-managed`](../reference/refusals.md#member-managed) for the name and the directory, `member-managed-shared` when two projects are registered on one repository, `member-managed-record` for a record and `member-managed-hook` for what the managed hook did not hand over.
Under `--managed` a member may also not change what decides: the files `agents.json`, `projects/` and `roles/` of the
configuration directory, `qargi agent add` and `rename`, `qargi project attach` and `adopt`, and the answers `repo.path` and `worktrees`.
An archive or a patch unpacked into a directory above one of those files (`tar -C`, `unzip -d`, `patch -d`) is refused, and so is a copy of a directory's content over one (`cp -r x/. DIR`,
`rsync -a x/ DIR`) when the content holds such a name or cannot be read yet. Unpack into a new directory and copy from there by name.

Two projects registered on one repository: a session started in that repository belongs to both, so every member of both is refused there. Start the session in a worktree that qargi makes for the project
(`qargi feature start NAME --project P --worktree`), or give each project a checkout of its own (`qargi project set P repo.path DIR`).

Known limits:

- A role or a member that the lead changes from read-only to write in the registry gets the write class in sessions that already run, whose own hook command still says `--class read-only`.
- A member the owner's exception leaves outside the sandbox is held by the text of its commands alone. What the text does not show can pass, as it can with the member's own hook: a verb whose name the command builds, a list handed to `xargs`, a script or a build, a script of qargi run by its path, `find DIR -exec sed -i`, `sponge`, the output file of a database shell, `chmod -R` on the directory, `git -C DIR init`, an unpacker other than `tar`, `unzip` and `patch` (`git apply` too), the names in an archive that leave its directory, `TAR_OPTIONS`, an unpack directory that a substitution, `read`, `printf -v` or an array gives, a source directory the same command changes before it copies it, and a variable read without its `$` (`printenv`, `envsubst`, `env.K` in `jq`, `declare -n`, a name in arithmetic such as `$((K))`, `$_` after a command that names the file, the environment as `awk` or `python3` reads it), and an assignment that fails or reads another name without the text saying so (`readonly "K"` or `x=K; readonly $x` before `K=b`, `declare -aA K=b`, `declare -i K=J` after `K=b`, `eval break` in the condition of a loop, `true && K=b & cat $K`). Only a place that the agent's user cannot write keeps these files from such a member for certain.
- `qargi doctor` does not see the settings in the main work tree when `repo.path` is a linked worktree of a repository whose separate git directory is itself named `.git` (`git clone --separate-git-dir DIR/.git`). Git names `DIR` as the main work tree there, so the row `managed-hooks` can say `ok`. Set `repo.path` to the main work tree.

The definition of a runtime says all of this as data: `barrier.hook.member_pointer`, `barrier.hook.agent_pointer` and `barrier.hook.project_dir_env` for the call, `barrier.hook_settings` for doctor.

## One agent, one run

The members of a session all start in the directory of the project, so a call does not show which run is the member's: the run is the one its path or its envelope names.
The guard therefore ties the agent to the run by the id in the hook's input (`barrier.hook.agent_pointer` of the runtime's definition, `agent_id` for Claude Code):

- The first call that names a run and passes every other rule ties the two to each other. From then on that agent reaches no other run, and no other agent reaches that run (`member-run-owner`). A call that is refused ties nothing.
- `QARGI_MEMBER_RUN` and a directory inside a run come first: a call made in a run is a call in that run. When the agent is tied to another one it is refused.
- The record lies in `run-owners/` of the state directory. Only the hook, `qargi local reassign` and `qargi local clean` write it. The guard refuses a member what would change it, `lib/run_owner.py` and `qargi __guard` run by hand too, and no box shows it. A record that cannot be read or written refuses the call (`member-run-owner-record`).
- An agent that is resumed keeps its id, and so its run. When it is gone for good, `qargi local reassign RUN` frees the run for a new agent; the old one gets no run until this one is cleaned, though a command it already started goes on. `qargi local clean` forgets who worked in the run.
- Give every run an agent of its own. An agent that is sent into a second run is refused until the first is cleaned; `qargi local reassign` does not help it, a new agent does.
- A search counts for every run inside its path that is not cleaned, a closed one too, a glob for those below the directory its fixed part names: one above the runs is refused when it would reach another run than the agent's.
- A call without an id is refused when it names a run, and under `--managed` always (`member-agent-id`). A client too old to send the id has every such call of its members refused: update it.

The rule holds for the envelope, for the file tools and for every tool called from a directory in a run. A writer whom the owner's exception leaves outside the sandbox is held to it only there: a bare shell command
made outside a run can still read, write, change and remove the files of another run (its clone, `OUT` and `TMP`). On a runtime whose definition names no `agent_pointer` members are not kept apart, and `qargi doctor`
says so in the row `member-runs`; where a managed hook runs the guard, every call of such members is refused instead (`member-agent-id`).

Known limits:

- A run that no agent has begun can be taken by the first call of the wrong member. The rightful one is then refused at its first call, so it shows; `qargi local reassign` frees the run.
- A call that an agent makes while `qargi local clean` removes its run can leave the agent tied to the cleaned run. It gets no other run; start a new agent.
- A `qargi local reassign` at the moment of a new agent's first call can leave the run held by an agent that was released already. The next agent is refused; run `qargi local reassign` once more and start a new agent.
- A hook that is stopped between the two files of its agent's first call leaves the agent tied and the run free. The agent's next call in that run finishes the tie. When another agent takes the run before that, the first one is refused there and in every other run. Start a new agent in its place, for a run of its own; `qargi local reassign` of the taken run would let go of both.
- An agent whose file in `run-owners/agents/` is damaged is refused in every run. `qargi local reassign` and `qargi local clean` settle it when the file of the run still names the agent, unless a directory lies in its place. That directory and any other damaged file are named by `qargi local reassign` and stay: remove them by hand once the agent has ended.
- The record needs hard links. On a state directory whose file system has none, every call in a run is refused (`member-run-owner-record`).
- An id that came back in a later session would still be tied to its old run until `qargi local clean` removes that run. Start another agent then.

## What the guard is

The guard refuses a call
it cannot read or decide (an internal error, input that is not JSON). The Claude Code member file sets `onFailure: "block"` on the hook (Claude
Code 2.1.295 or later) so that a hook that cannot start, for example because `qargi` is not on `PATH`,
blocks the call; on a runtime that does not enforce it such a call goes through. Frontmatter
hooks of a project-level agent run only once you trust the workspace.

It reads the text of a command, so it does not see a script written earlier and then run, code that opens a file itself, or a path or verb whose name the command builds in a way it does not refuse. In a clone of qargi the clone's own `install.sh` is the member's file and is not refused: run with the account's home it would move the installed copy to the clone. The member sandbox bounds what they reach, and your review of the patches has to find them.

The guard is a second barrier beside the credential-free git
wrapper. Its command and path checks are best effort. The [member sandbox](member-sandbox.md) isolates each in-session shell script or the command runtime process. File tools in the lead session rely on guard path checks. `qargi local verify` and `qargi review check` inspect the result.

Codex members have no guard hook. The outer process sandbox limits the host files they see. Codex applies its own class and network restrictions to shell commands. The credential-free git wrapper and disabled push URL obstruct ordinary pushes. `qargi local verify` compares snapshots of local refs and available origin heads and tags under the [documented exclusions](../development/architecture.md#the-life-of-a-local-run). Transient activity and other destinations need separate evidence. See [Codex as lead and as member](codex.md).

The lead's run verbs and the guard's MCP policy use the exact supported class in the lead registry. A missing or invalid class refuses those permission decisions and preserves the run for investigation; the member's class file supplies no fallback there. Pre-existing guard paths that tighten shell and write calls still consult the member class file. Those paths have not been migrated, and this change does not expand the guard's heuristics. Preserve or copy wanted legacy work before `clean --discard`, which deliberately removes its evidence. This [legacy recovery](verification-lifecycle.md#legacy-preparation) proves no process quiescence and is available only to genuinely unmarked registered runs without private lifecycle remnants.

A member's `review check` is structural only when `QARGI_MEMBER_RUN` resolves to the run being inspected (the parent of OUT, or RUN when given directly). The marker does not authenticate a lead or grant verification. The check reads no lead registry, runs no lead inspection or scrub and writes no trusted state or cache; a mismatched marker refuses. For a report, or a run without commits, it compares what the member can read (the report, the manifest and `RUN/dispatch.json`) and prints that the binding to the lead's record was not checked. The lead's check makes that comparison and fails when the private record is missing or unreadable. The runtime normally places HOME under the run, but HOME placement is not the marker validation rule. Lead review checks validate the authoritative class before renewing the lease. A member that works in the lead's own session (no `qargi local run`) has no marker: a `review check` made with the current directory in a run `qargi local prepare` made (its clone, OUT or the run directory) or in the TMP the lead's registry names for it is a member's as well, so it renews no lease, writes no history entry and runs no scrub. `review apply` and `review save` are the lead's: `apply` renews the lease and runs the declared scrub wherever it is made from, and only the variable skips the scrub; `save` stores the report wherever it is made from, and only the variable refuses it.

`feature finish` strictly validates project answers and one complete registry buffer, then enumerates those same parsed records. Structurally valid records for confirmed-absent run paths do not block solely for missing repository identity. Existing, linked or inaccessible paths with missing identity refuse. This rule is independent of record age and changes no stored history. A missing new registry may be empty; a dangling, unreadable or malformed registry, unknown project identity, reader error or empty exit-1 response refuses. Exit 1 with valid rows means open runs. This removes the separate validation and tolerant reread path. Preparation is not coordinated through the eventual merge, so this is no guarantee of atomic membership across that merge.

Clone inspection supports ordinary prepared clones only within the [supported layouts and limits](providers.md) described below: plain clone and `.git` directories, files ref storage, SHA-1 or SHA-256, and no Git extensions beyond `objectFormat`. It copies the entire object and ref stores along with HEAD, config, index and packed refs. The total copied regular-file bytes may not exceed 512 MiB; config alone may not exceed 1 MiB. There are at most 100,000 traversal/read steps, 64 directory levels below each copied top-level entry, a 60-second copy traversal budget and a 60-second timeout for each Git subprocess. Steps include directory enumeration, copied nodes and each read block of up to 1 MiB. These fixed limits remain in 0.2.13, including for an ordinary prepared clone with a large object store.

Inspection refuses metadata indirection, disables transports, replacement objects and helper execution, and isolates Git from the owner's configuration and credentials. `local run`, `local verify`, `review check` and `local clean` show a sanitized failure reason, such as a byte, traversal, depth or time limit, unsupported metadata or unreadable storage, without config values or subprocess error text. Failure is unknown, never a clean worktree or zero commits. Ordinary clean preserves the run, TMP, output, saved evidence and state when worktree inspection is unknown, even when commit inspection succeeds; unknown commit state also refuses ordinary clean. Before deliberately dropping a run with `--discard`, preserve its patches, report and refreshed sign-in residue by copying them out. A file the member left in OUT beside the standard set (a `proposed-*.diff`, say) needs no copy: clean, with or without `--discard`, keeps it in `<state>/runs-kept/ID`, up to 64 MiB each (a larger one is refused by a plain clean and dropped with the run by `--discard`, so copy a wanted one out first). Clean keeps, by the same rules, the side files of every other generation of the output that it deletes with the run: the saved copy that `verify` made (`<state>/runs/ID/out`, which a later `verify` does not refresh, so it can hold a file that OUT no longer has) and the copies of earlier attempts that the lifecycle retained (`<state>/attempts/ID/aN.saved.K/out`), and the copy that a save of `verify` cut off while it copied left (`<state>/attempts/ID/save.stage/out`, removed only once its files are kept); the same holds for a run whose directory is gone. A name that has the same bytes in several generations is kept once; one that has other bytes in a generation is kept again as `NAME.LABEL` (`proposed.diff.saved`), and clean never copies one generation over another (when that second name is itself a file, it refuses). A file over 64 MiB in any of them stops a plain clean, naming the generation. A clean that was stopped after it recorded its cleanup (`<state>/attempts/ID.clean.json`) is finished by the next clean, which first keeps again, by the same rules, what the generations hold now (OUT where the run is or where the stopped clean moved it, the saved and the retained copies, also when the stopped clean had begun to delete them), so a file added or grown since is neither deleted unseen nor exempt from the limit, unless the record shows that exactly these contents were kept (it holds a digest of what was kept of each generation) and the kept files are still in `runs-kept` as it records them (it holds each name a kept file went to, with the SHA-256 of its bytes: one that was edited or removed there since is kept again, under the next free name when the name holds other bytes, never over them; when it could not list them, `kept_files` is null (a name not valid UTF-8, or a list too long to record), nothing proves that `runs-kept` still holds them, and every file is kept again, a file `runs-kept` holds with the same bytes being found kept already). The record also carries whether the first clean was a `--discard`: a plain clean is never finished as a discard (`--discard` on its resume is refused), and a cleanup begun as a discard drops what it cannot keep of what has changed since only when its resume says `--discard` too (of what its digests show unchanged, a file the discard dropped still goes, and a file the record lists as kept is kept again or the plain resume stops with nothing removed; a record whose `kept_files` is null counts every file as kept). A plain clean refuses, with nothing removed, when it cannot inspect OUT whole (a directory it cannot read, a size it cannot take) or cannot make a copy; `--discard` names what it could not inspect and goes on. A copy is written to a new file in `<state>/runs-kept/ID` and renamed into place once it is complete, no link is followed below `runs-kept` or at the name of the copy, and a copy that fails never truncates or removes an earlier copy. A clean, first or resumed, never copies over a file that `runs-kept/ID` holds already: a file of the same bytes is kept already, and one of other bytes (a copy an earlier, stopped clean made, or a kept file you changed) stays, the new copy taking the next free name (`NAME.LABEL`, then `NAME.LABEL.2` and so on). A clean copy does not itself reduce an oversized object store, and config cannot raise these limits. Do not run Git in a member's clone. Copies can combine concurrent states; inspection is not an immutable snapshot and cannot contain processes that leave the original group. SIGKILL can leave a private inspection directory in lead state; this change adds no stale-directory sweeper.
