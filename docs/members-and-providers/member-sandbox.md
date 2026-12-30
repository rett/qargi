# The local member sandbox

Start with the run's **CARD**. A `BOX:` line gives the exact shell invocation for that run. Without one, use the command runtime's tools directly. In either case the task's paths, scope and reporting rules still apply.

| Local dispatch | What qargi puts in bubblewrap | What that means for a member |
| --- | --- | --- |
| In-session, such as Claude Code | One shell script per call | Use the envelope for Bash and Monitor. The lead session and host file tools stay outside. |
| Command, such as Codex | The runtime process and its children | No envelope. The runtime can further restrict the member's commands. |

## Before dispatch

Run `qargi doctor PROJECT` on the dispatch host. Check the member sandbox, nested namespace and leak results. An unavailable probe or a leak check marked unknown gives no evidence of containment. Linux needs bubblewrap and usable unprivileged user namespaces. Different modes can give different results on the same machine.

The `member-sandbox` check summarizes the `isolation` rows for all enabled local runtimes. If doctor cannot resolve a configured local runtime, the check fails even when the host probe succeeds. It reports the host probe alone when there is no project or when the project's selection resolves only to a cloud runtime and there are no extra local runtimes. A missing or malformed provider definition cannot establish that a project is cloud-only.

In-session runtimes need the per-call view and a usable guard. Command runtimes need their declared process view. A missing or failed requirement gives `fail` unless the owner accepted that runtime for writes, in which case it gives `expected`. The exception never covers read-only runs. An accepted in-session runtime gives `expected` even when its probe passes, because the exception lets its writers work outside the sandbox. When write and read-only runs get different levels, the row names both and says why. In `--json`, `level` is the write level and `read_only_level` the other. A command-only project can pass even when the per-call view is unavailable. The separate leak check uses that view and then reports `unknown`.

An in-session member is held to its envelope by the hook in its own file. Where a setting lets only managed hooks run, or none, that hook does not run: the row `managed-hooks` warns and `member-sandbox` and `isolation` say `unknown` for the runtime instead of `strong`, however well the probe passes. The same rows are `unknown` when doctor cannot read a place where such a setting may stand, or when the runtime's definition does not say which settings these are (`barrier.hook_settings`). [Where only managed hooks run](README.md#where-only-managed-hooks-run) has the way out. Dispatch looks at the same settings and then prints `SANDBOX=unknown (REASON)`. That refuses nothing: with a managed hook that passes the members' calls on, as described there, the member is held, which qargi cannot see.

A `member-sandbox-checkouts` row appears when a registered checkout is not a directory, cannot be resolved, is not an absolute path or is the filesystem root. It names the project and setting to correct (`repo.path` or `worktrees.root`) and what is wrong, without the path. For a run stopped by its own registered repository, it names the run ID. Correct a setting with `qargi project set PROJECT KEY DIR`; for a path that cannot be resolved you can instead make it reachable again. The row does not cover a checkout that contains a run's directories or its TMP: setup refuses that run with a bind conflict. The row reads `unknown` if doctor cannot read the registrations. Members see only that a registered checkout is at fault, not which one.

For a runtime requesting nested user namespaces, doctor also tries to launch bubblewrap inside the process sandbox. If that probe fails, `member-sandbox-nested` warns and doctor checks the outer process view on its own using the same settings as dispatch. A working outer sandbox can still give `strong` isolation. The warning means the client's own sandbox may have trouble starting.

For a selected local runtime, `qargi agent for` and `qargi local prepare` probe the corresponding mode before dispatch. Look for `SANDBOX=strong`, `SANDBOX=unknown (REASON)` or `SANDBOX=weak (accepted by WHO at WHEN)`. Strong means the runtime defines how to attach the sandbox, its mode passed the host probe and, for an in-session writer, no [exception](#exceptions-and-limits) covers the run and no setting keeps its hook from running. Unknown means that all but the last holds, and the reason says which setting it is or what could not be read. An in-session writer covered by the owner's exception is weak even when the probe passes. A command runtime is weak only when its process sandbox is missing or fails its probe. Dispatch reports `weak` for an accepted command writer whatever made the probe fail, but `qargi local run` still refuses the launch if the cause is qargi's own sandbox policy, such as a registered checkout it cannot hide. A missing required sandbox stops dispatch with `member-sandbox-off`. The read-only barrier is a separate requirement.

When the sandbox attaches for an in-session runtime, `qargi agent for` first renders the selected member again using its registered settings and the project's enabled extensions. It checks the runtime, location, recorded hashes, configuration copy and registered file. A missing extension or a stale or missing file stops selection in both text and JSON mode. This includes a writer whom the exception makes weak.

The member file in the current checkout must also match. As with `qargi project link`, a directory inside a worktree of the project's repository selects that worktree. Elsewhere qargi uses `repo.path`. A trailing slash in `repo.path` is valid for direct installations. This check covers direct installations, directory links, individual links and copies.

Save any hand edits before running `qargi agent refresh NAME --project P`. Refresh writes the registered location. If the runtime changed its directory or file name, register the member again in the new layout. For linked agents, check `qargi project link P --resource agents` in the worktree. For direct installations, copy the current member file into the worktree or start the session in the registered checkout. Restart the session to load the updated file. Doctor checks the runtime definition and host independently of individual members.

For in-session dispatch, the agent map must write one unconditional `hooks` field. Set `refuse_if_missing` to `true` or include both `write` and `read-only` in `guarantee_for`. Either requirement takes precedence over `degrade`. On its own, `degrade: refuse` still allows a missing field.

The check requires a literal `value`. An unused `default` and an empty `transform` list leave it unchanged. Qargi cannot establish coverage from text templates, separate conditional fields, `from`, resolvers or any hook transform, even if a sample render looks identical.

The `PreToolUse` matchers must explicitly list every shell, write, read and search tool declared by the hook, including host file tools. Each needs a synchronous command hook with the exact template `{barrier.guard_command}` and `onFailure: block`. Every native name in the tool map for `shell` or `monitor` must be a shell tool, `edit` and `write` must be write tools, `read` a read tool, and `search_text` and `search_files` search tools.

Map each required tool (`shell`, `read`, `edit` and `write`) to at least one native name. To drop an optional tool such as `monitor`, `search_text` or `search_files`, omit its mapping or use `[]`. An empty string adds a blank name and fails the check.

The `tools` field can keep the mapped list or apply a single `join` with the default comma and space. The renderer accepts `"join"`, `{"join": ", "}` and either form in a one-element list. Other separators and additional transforms fail the sandbox check.

Qargi recognizes literal names separated by `|`. For MCP, it requires the literal prefix before the first placeholder in the validated `resources.mcp.permission_rule`, followed by `.*`. For example, `mcp__{server}__{tool}` requires `mcp__.*`. A rule with no prefix cannot establish coverage.

An enabled extension can supply the project's agent renderer or agent directory. The hook protocol and any MCP naming rule must come from the runtime itself because the guard reads them directly from that definition. These checks cannot establish that a live session trusts the workspace, loads the member file or honors the hook.

A real `qargi local run RUN` checks the registered run and probes the process mode again before starting an attempt or refreshing a sign-in. The launcher holds directory locks from the first refresh through dispatch. A dry run shows the [proposed command](providers.md#which-program-runs) without testing containment at launch. An invalid mount or failed containment report stops the launch.

## One shell call

Only in-session runs can use the envelope. `qargi local prepare` records `in_session_runtime` in the lead's registry even for a single runtime. Both the guard and `__box` require this field and reject a conflicting `runtime` or any `command_request`. Prepare a new run if the field is missing. Changing the project's provider cannot turn an in-session run into a command launch.

When `QARGI_MEMBER_RUN` is set, the envelope must name that run. The guard checks the hook runtime for shell and host file calls. For a host file call it follows links and checks every registered TMP containing the target, even inside the caller's clone or TMP. Searches also check registered runs and TMPs beneath the search root. A command run's files are off limits to in-session members, including accepted writers.

An external TMP can survive a missing RUN during [cleanup recovery](verification-lifecycle.md). The guard uses the last registry entry for each resolved RUN. Until that entry records `cleaned`, a command run's TMP stays off limits even if the run is closed or its directory is gone. A missing RUN can never grant access through its TMP. After cleanup the old TMP registration no longer restricts reuse of the path.

Both the per-call and process sandboxes hide every other run's registered TMP until cleanup, including directories under a custom `QARGI_RUN_TMP`. They leave unrelated siblings alone. Launch fails if qargi cannot read the registry or if a bind would expose another run's TMP.

A running sandbox cannot pick up new registry entries. To keep a later run's clone, private home and TMP hidden, `qargi local prepare` checks the resolved `--scratch` directory and any external TMP parent independently. Each must be at or below a directory both sandbox shapes always hide. These are the account home, `/tmp`, `/var/tmp` and `/dev/shm`. Changing `HOME` alone cannot add a safe location.

For example, use `~/.cache/qargi-runs` in the account home for scratch and leave TMP at its default under `/dev/shm`. When the runtime hides the temporary parent or it is unavailable, TMP goes in `RUN/tmp`. The scratch check applies in either case. Codex also requires scratch outside `/dev`.

Runs can share a parent. A past scratch parent stays masked and off limits to tool binds even after cleanup. A later RUN or external TMP can live beneath it. Neither may contain the parent or overlap another run, its TMP, a tool bind or a protected site. A TMP counts both under its registered name and where links lead. For registered checkouts and worktree roots, qargi checks both the normalized spelling and the location reached by following links before processing `..`. Closed runs reserve their paths until cleanup.

Preparation, sandbox setup and host file calls refuse duplicate JSON keys in the registry and ambiguous lifecycle records. Each lifecycle ID must match the generated name (a `qargi.` prefix and six ASCII letters or digits). Each ID must identify one resolved RUN and vice versa. A legacy entry cannot take over either claim. Aliases for the same lifecycle ID and directory retain the latest cleanup status. Qargi leaves the records unchanged.

Before allowing a host file call, even for an accepted writer, the guard checks the registries in the configured state directory, the qargi home’s state directory and the default state directory. Each registry must be a regular file of at most 8 MiB. Missing registries are allowed. The last entry for each resolved RUN counts within a registry. If registries disagree on that entry, the guard refuses the call because it cannot order updates across files.

Registry validation, sandbox visibility and the ordinary file checks share one five-second budget. The guard refuses a host file call that exceeds it.

For legacy-only histories, the last record for the resolved RUN determines cleanup even when an alias has a different name. When present, `closed` and `cleaned` must be valid UTC timestamps in the form `2026-01-02T00:00:00Z`. Only `cleaned` releases a reservation. Invalid markers stop preparation and launch.

Concurrent preparations share a state directory lock through registration or rollback. Before launch, qargi takes it exclusively, rereads the registry, checks all binds against other runs and TMPs and locks mounted directories against later allocations, even after renames or tool changes. It releases the state lock before starting the command. Retry launch if the scratch parents, checkouts or login paths changed or the state lock stayed busy for ten seconds. For a bind conflict choose separate paths. For a locked directory you can also wait for the member to finish.

For a writer accepted without an outer sandbox, qargi rechecks the owner’s permission, current reservations and protected sites before the attempt and before each sign-in refresh, client version query and dispatch. It holds directory locks on RUN and TMP through dispatch. A failed check stops the launch.

At the final registry read, prepared commands and per-call launches require an open registration with the same fields, values and JSON types. This includes the role (`ability`), profile and runtime markers. Any `closed` or `cleaned` key stops launch, even with a value of `false` or `null`. Starting a command attempt can remove the `verified` field. No other registration change is allowed.

After the allocation wait, both strong and accepted command launches recheck the resolved program and any pinned script before each sign-in refresh, version query and dispatch. This includes programs shipped in a runtime definition or copied from a sealed pack. A link at the pinned path or in a parent directory stops launch even if it reaches the original file. Qargi also rechecks the prepared RUN and TMP under the lifecycle lock. Replacing either directory or losing the TMP generation token stops the launch even when the registered paths stay the same.

For a lifecycle run, `local clean` accepts trailing slashes on a TMP path that matches the recorded ownership. Later preparations and sandbox launches accept that spelling only for another run with a valid `cleaned` timestamp. The generated RUN and TMP must both be gone, with no links at either name or in their parents. The paths must otherwise be canonical. The sandbox still hides the scratch parent. It grants no access and leaves the registry unchanged.

Some historical registry entries predate the `tmpdir` field. If the run directory is gone, the sandbox still hides its parent. The entry grants no access. Qargi cannot infer or hide a separate external TMP from that entry alone. It never consults files in the run directory to fill the gap. Sandbox setup fails if that historical run still exists, a lifecycle entry lacks `tmpdir` or an explicit TMP is invalid outside the exceptions described here. A doctor probe can run before the registry exists.

Before lifecycle registration, prepare could preserve interior `./` or repeated slashes in the scratch path, the TMP path or both. TMP could be an external `qargi-run.XXXXXX` directory or the `tmp` child of the same `qargi.XXXXXX` run. The sandbox accepts these spellings only for a historical entry with a valid `cleaned` timestamp when both paths are absent. A dangling link at either name blocks the exception. Both paths must be absolute, with no `..` component, leading double slash, trailing slash or trailing `/.`.

This covers entries from before prepare recorded the repository, entries with a repository or URL, and entries that also carry a project and answers snapshot, with or without the role class. The sandbox masks only the normalized scratch parent. It leaves the registry untouched and grants no access from those fields. Entries with lifecycle or runtime launch fields cannot use this exception.

Legacy cleanup can leave a `cleaned` timestamp and optional `clean_timings` on such an entry. The entry of a read-only run can also hold `report_scan_sha256`, the digest that verification of its report recorded. The sandbox still checks that the run is absent. A dangling link at the run name also blocks setup.

For a vanished run from before `tmpdir`, the sandbox accepts an absolute run name with interior `.` components or repeated interior slashes. It normalizes the parent mask in memory and leaves the registry unchanged. Relative paths, `..` components and trailing slashes remain invalid.

A hook can run in the lead's directory without a run marker. In that case the guard uses the run named in the envelope or identified by the file path or registered TMP. Project and role alone cannot distinguish tasks that share both.

For in-session runs, the absolute tool and run paths must contain only ASCII letters, digits, slashes, dots, underscores and hyphens. `qargi local prepare` checks the tool root and resolved `--scratch` path before creating the run. Command runtimes do not use this envelope.

Copy the opening line from CARD **without** the label `BOX: `. Keep the absolute tool and run paths exactly as printed. Replace `COMMAND` with the whole script. For example, a call to inspect a run could look like this with the paths from its card.

```sh
/opt/qargi/bin/qargi __box /work/runs/qargi.example <<'QARGI_BOX'
pwd
printf '%s\n' "$CLONE" "$TMPDIR"
QARGI_BOX
```

The opening quote keeps expansion inside the sandbox. Put nothing before the opening line or after the closing line. The closing tag stands alone, unquoted and unindented. If the body needs that exact line, append the same suffix to both tags (up to 32 ASCII letters, digits or underscores). The guard limits the whole command to 262144 characters. `__box` accepts at most 1 MiB of UTF-8 script, with no NUL.

The hook checks the envelope, open run, project, role and class, then judges the body as a command in CLONE. It reports `member-box-envelope` for a malformed call and `member-box-run` for a run mismatch. A run belongs to the first agent that works in it: `member-run-owner` refuses it to another one ([One agent, one run](README.md#one-agent-one-run)). Report refusals with their codes. The launcher takes the run and TMP from the lead's registry, checks prepared run identity and starts Bash in CLONE with null standard input. A setup failure reports `qargi box:` and exits 125. A started script returns its own status, which may itself be 125.

For a run with a lifecycle record, both per-call and command launches wait for allocations and confirm the active registration before checking the prepared RUN and TMP directories and the TMP generation token. Replacing RUN stops launch even when an external TMP stays intact. The launcher makes no further registry read before handoff.

Each call gets fresh process and private network namespaces and no nested user namespaces. Its `/dev` is a temporary file system of its own, writable for the length of the call, with the basic devices and private pseudo-terminals, so programs and tests that open a terminal work. The host’s terminals are not visible and a call starts without a controlling terminal. A call whose standard output is a terminal is refused: send the output to a pipe or a file. The host needs `/dev/tty` and must let bubblewrap mount devpts. **Run a test server and its client in one script.** Have the test harness start the server on loopback, wait for readiness, run the client and stop the server before returning. A later call cannot connect to that listener. Run the entire call through the runtime's background facility for a long test. When the script ends, every process it left behind is killed, and the call returns when they are gone, so their locks, ports and files are free for the next call. If one is still there after 30 seconds, the call fails with 125 and `the helper did not report the step's end`. Shell variables, directory changes and private temporary mounts also disappear between calls.

## Files and reports

The outer sandbox mounts the host root read-only and masks both host homes, shared temporary areas, runtime sockets, registered checkouts and run parents, qargi configuration, state and [shipped login paths](providers.md#shipped-member-sandbox-policy). It exposes the registered run read-only with specific mounts inside it. A registered checkout that exists but is not a directory cannot be masked. Unless another mask already covers it, sandbox setup fails for every project until `repo.path` or `worktrees.root` is corrected. A checkout that cannot be resolved has the same effect even below a mask. Causes include a path below a file, a directory this account cannot enter, a link loop or a mount that returns errors. A missing path needs no mask and stops nothing. The same checks apply to the repository in a run's registry entry but stop only that run. Use the paths supplied, including TMP when it is outside RUN.

| Path | Use |
| --- | --- |
| CLONE | Writable for a write role, including its Git directory. Read-only for review. Use the supplied GIT wrapper. |
| OUT | Writable in the outer view. Follow CARD for the files a member may actually write. |
| TMP | Writable scratch in the outer view. `TMPDIR` points here. Use `mktemp -d -p "$TMP"` when permitted. |
| RUN/home | Writable private home for the runtime and tool caches. Keep results in OUT. |
| Other run files | Read-only, including the contract and wrapper. A runtime may get a separate writable destination for its final message. |

The child gets a scrubbed environment. The box exposes selected project answers, the scan allowlist and install record when present, a registry containing this run alone and empty stand-ins for other records. Project settings `sandbox.member.binds` and `sandbox.member.env_pass` can add validated read-only tool directories and environment names. Check their contents and values for secrets. For example, a Go project whose module cache lies in the account home needs `["~/go/pkg/mod"]` in `sandbox.member.binds` and `["GOMODCACHE"]` in `sandbox.member.env_pass`, with that variable set in the lead's session. Its build cache then falls in RUN/home, private to the run. Do not bind a shared build cache. Compare the tests that fail or are skipped inside the sandbox and outside it before you rely on a project's checks there. Hidden client binaries and pinned scripts can be bound individually for command dispatch.

With `install.sh --user` (including `--copy`), both sandbox modes put a private read-only directory first on `PATH`. Its only entry links `qargi` to the recorded tool’s `bin/qargi`, so the host’s `~/.local/bin` stays hidden. The recorded root must be an absolute, normalized path without colons or control characters and pass the tool bind checks. The command must be a regular executable with no symlinks in its path. Without an install record, the sandbox leaves the scrubbed `PATH` unchanged.

Before sign-in refresh or an attempt, a strong command launch checks the runtime’s `dispatch.hidden_paths` prefixes against the private link `/tmp/.qargi-bin/qargi` by name only. For the installed `bin/qargi` and `lib` directory, it checks both the original spelling and the resolved endpoint. A match stops launch with `member-sandbox-off`. Choose a runtime that exposes these paths or move the installation outside the masks. This check can miss intermediate symlinks and cannot establish that the command works inside the runtime.

For a review whose CARD allows scratch writes, copy CLONE into a fresh directory under TMP. Apply patches and run writing checks **in that copy only**. Leave the original clone untouched. Use the file-writing tool for the report and manifest in OUT. Shell redirection of report text can trigger command checks on the prose. Follow the contract's reporting fallback if the tool refuses. Writers use Git to produce patches and the bundle, and the file tool for written results.

The lead's private record of the run is masked in the box. A member's own `qargi review check` therefore checks the report and manifest against the files it can see and prints `binding to the lead's record: not checked`. That note is no failure. The lead's check compares the product with the private record. For the same reason `qargi local report` takes the base commit of a new `manifest.json` from `RUN/refs.before`. It keeps a manifest that is already there.

For a final-message review such as Codex, write nothing, even in TMP or OUT. Read patches as text, report checks that need writes or the unpublished output as unrun, and quote the recorded secret scan as directed. qargi publishes the final report and generates the review manifest. A Codex **writer** still produces the patches, bundle, log, series and manifest. Its last message replaces OUT/report.md.

## Process settings

A command runtime declares `dispatch.sandbox` with `net` (private or host), `userns` (disabled or nested) and `dev` (minimal or full). The process can receive the prompt on standard input. The [Codex definition](codex.md#platform-and-sandbox) requests host networking for the client, nested user namespaces and a full sandbox device set. Its own shell sandbox restricts network access and applies the class-specific write policy. A networked client and a shell without network access can therefore coexist. Codex has no qargi guard hook.

## Exceptions and limits

- The owner can plan `qargi provider accept NAME --surface local --no-sandbox --asked "reason"` for one project and runtime. Applying requires a plan token and the owner's words including `members are not sandboxed`. The record in `models.accept_no_sandbox.local.NAME` covers **write roles only**. A command launch can proceed without the outer sandbox if the mode is absent or the host cannot run it. A policy that cannot be established, or a sandbox helper that does not match this version of qargi, stops the launch instead. The registry, policy and actual RUN and TMP must still pass their checks. A successful probe still selects the process sandbox.
- The in-session guard reads the exception on each call. For a covered writer it can allow bare commands and omit sandbox path checks, so `qargi agent for`, `qargi local prepare` and doctor report that writer as weak even when the probe passes. Read-only runs of the same runtime stay strong. A missing or malformed record gives no exception. An exception recorded after preparation applies from the next call, whatever level preparation printed. The card still supplies the envelope. An enveloped command still goes through the guard and `__box`, which cannot run without working containment. Never retry a refusal outside the envelope.
- Without the member sandbox a member's own program runs as your user and can write qargi's state: the approved copy of `runs.owned_refs`, the registry of runs and the baselines that refs are compared with. The guard refuses the commands it can read, not what a program does, so `qargi local verify` and `qargi local clean` then rest on that member's good behaviour.
- `--no-barrier` concerns the runtime's read-only barrier. `--reads` acknowledges the runtime's read exposure. Neither waives the member sandbox. A strong run still exposes readable files outside the masks, the run's own data and any credentials deliberately supplied to the client.
- Host file tools use guard checks on resolved paths, including search roots (`member-box-path`). A link can change between check and open. The guard's command analysis is best effort. Hosted services and MCP tools have their own access and may transmit data. Treat tool output, transcripts and returned files as potentially sensitive.
- The number of pseudo-terminals is limited for the whole host. A call that opens very many can leave other sandboxes and containers without one until it ends.
- Inspect what came back with `qargi local verify` and `qargi review check`. These checks cannot reconstruct every read or external action.

## Offline checks

From a checkout with a scratch HOME, these focused tests exercise the policy, launcher, guard and both dispatch modes using fixtures. They require no model session.

```sh
python3 tests/test_member_sandbox.py Policy Invocation
python3 tests/test_member_box.py Dispatch
python3 tests/test_guard.py Envelope SandboxPaths
bash tests/test_member_sandbox_dispatch.sh
```

To check the envelope example against the guard's syntax without starting a run, execute this from the same checkout. The example must match as a whole and an extra command outside it must fail.

```sh
python3 - <<'PY'
from pathlib import Path
import sys
sys.path.insert(0, "lib")
import guard
page = Path("docs/members-and-providers/member-sandbox.md").read_text()
example = page.split("```sh\n", 1)[1].split("```", 1)[0]
pattern = guard.box_pattern("/opt/qargi")
assert pattern.fullmatch(example)
assert not pattern.fullmatch(example + "pwd\n")
print("Envelope matches the guard pattern")
PY
```
