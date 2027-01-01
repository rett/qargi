# A whole-suite run for another host

`qargi suite serve` runs the whole suite of one exact commit on this host for another one and signs the result. It is what `ssh` starts on the host that runs: one request on standard input, one JSON object on standard output, nothing pushed anywhere. The host that asks is the one where `qargi feature verify NAME --on DEST` runs. This page describes both: what to set up, what the asking host decides, the request, the run and the signed document.

A pass from another host counts for `qargi feature finish` and never for a release.

The run is the one `qargi feature verify` makes: the same loader of the project, the same checkout, the same [queue](suite-queue.md), the same launcher ([verify.environment](verify-environment.md)), the same log and [history](history.md). What differs is where it is made (a throwaway clone and not the project's own repository) and that a difference between the two hosts ends it before the suite starts.

## `feature verify --on`

```
qargi feature verify NAME --on DEST [--again] [--queue-wait SECONDS]
```

`DEST` is a destination of `ssh` (a host of its configuration, `USER@HOST` or `ssh://USER@HOST:PORT`). Every call is `ssh -T -o BatchMode=yes -o ConnectTimeout=10 -- DEST qargi suite serve`, with a bound of 30 seconds for a question and 300 for a start, so `ssh` must reach the host without asking anything.

The setup, once per project and host:

1. On the other host: what [the next section](#what-the-host-needs) lists.
2. Here: `qargi feature verify NAME --on DEST` names the key of that host and the command that accepts it (`remote-verify-host-unknown`). Compare the key with `credentials/marshal_ed25519.pub` there; the owner accepts it with [`qargi marshal signers add --suite`](../flow/marshal.md).
3. Here: one local whole-suite pass that landed on develop, whose suite reported what it did not run. A first list with lines in it is made only by a `feature finish` with the owner's words. It leaves the [list of this host](skip-report.md#the-reference), without which a run elsewhere cannot be compared (`remote-verify-no-reference`).

What the verb does:

0. Before anything else, and before anything is asked or sent, it makes the checks of `feature finish` that need no run, as `feature verify` on this host does: a head that finish would refuse today is refused as [`verify-not-finishable`](refusals.md#verify-not-finishable) and ssh is never called, unless `--checkpoint` is given ([git-flow](../flow/git-flow.md)).
1. A pass recorded for the head is enough while it counts, wherever it was made; `--again` runs the commit all the same. A record that no longer says what was signed is written again from the result that is stored there.
2. It runs the project's doctor command on a checkout of the head and asks the other host what it holds. An unknown key, another qargi, project, test command or `verify.environment` ends it before a commit is sent.
3. It takes a result that is stored there when it ended after every run of the commit that is known here, waits for a run that goes on, and otherwise sends the commit (a git bundle of what that host lacks) and asks for a run. Nothing is pushed.
4. It asks again after 5 seconds and then each minute, and prints a line when the state changed. A question that is not answered is asked again. Ctrl-C (exit 130) leaves the run there; the same command shows it again and takes its result. Several calls may wait for one run: each of them takes and shows its result, and none starts another run.
5. It judges the result and records it.

The newest run decides: a result that is not newer than the last run known here starts a new run and is not taken. The run that the verb itself started is newer than all that was known when it started, and its signed document shows that it is that run by the `nonce` of the request; any other result that comes after a start is held to the times. A fail refuses nothing later: the same commit may run again, there or here. The two clocks are compared for this, so keep them set; a result from more than ten minutes in the future is refused.

## When a pass counts

| What must hold | Otherwise |
| --- | --- |
| the document is one of exactly this project, commit and tree, of the test command (or gates) and the `verify.environment` of this host, with no part of it waived | `remote-verdict-invalid` |
| its signature verifies under a key the owner accepted for the project | `remote-verdict-invalid` |
| the version and the code of qargi there are those here | `remote-verify-differs` |
| the doctor command, its exit status and its lines are those here | `remote-verify-differs` |
| the report of the lines not run is complete, holds no line that is not in the list of this host (repeats count), is not empty when that list has lines, and lacks at most half of them | `remote-verify-skips` |

A refusal records nothing, and the result stays there: the same command judges it again, and `--again` asks for a new run. A fail is recorded without the signature and the comparisons once it is of the commit asked for, since it lets nothing pass. A document of either result whose gates, parts of `verify.environment`, `mode` or `run` do not have the form that a run gives them is refused with `remote-verdict-invalid`, so nothing another host wrote reaches the terminal unchecked.

The record of the branch is then the document with a member `remote`: `principal`, `document` (the exact text that was signed), `signature` and `reference` (`sha`, `at`, `lines` and `lacking` of the list it was compared with). `feature status` names the host. `feature finish` compares the record with the signed text member for member and verifies the signature again, before its plan and once more on the merge it built, also when it completes a finish that was cut off: an edited record, or one whose key the owner took back, is refused with `finish-remote-unproven`. Its plan says where the run was made and gives no proof line, so CI runs the whole suite of the merge. Develop gets no record and no new list from such a finish, so `release start` refuses until a whole-suite run of this host has passed at the head of develop (`qargi release verify VERSION`, or the finish of a later feature whose run was made here).

The [history](history.md) of this host gets an entry with `host` for each result it took.

## What accepting a key means

The owner accepts a key with `qargi marshal signers add --suite`. Accepting it means believing that host:

- What it says is its own statement: its doctor lines, its report of the lines not run and its result. The comparisons of [the table above](#when-a-pass-counts) find honest differences only.
- Whatever runs on that host as the user who owns the key can read it and sign a pass for any commit of the project. The suite of every commit sent there runs as that user.
- The acceptance protects what counts, not what is sent. A commit is sent to whatever the ssh destination reaches once its answer names an accepted key; that it holds the key shows only in the signature of the result. The host key check of `ssh` is what keeps unpublished work from another host.

What bounds it:

- The plan of `feature finish` names the key that signed the pass, and a finish that has no pass of this host always takes the owner's words ([Without your words](../flow/git-flow.md#without-your-words)).
- The finish gives no proof line, so CI runs the whole suite of the merge.
- The pass never serves a release: develop gets no record from such a finish, and `release start` refuses until a whole-suite run of this host has passed at the head of develop (`qargi release verify VERSION`, or the finish of a later feature whose run was made here). The release verbs check this themselves: where one needs the pass of this host (`release start` on develop, `release finish` without origin or with `--ignore-checks`), a record with `remote` does not count, and the refusal says that the run was made on another host and names `qargi release verify VERSION`.
- Removing the line (`qargi marshal signers remove --suite`) ends what its passes count for: `feature finish` verifies the signature again.

## What the host needs

- the project under the same name, with the same `test_command` or [gates](../flow/git-flow.md), the same `verify.environment` and a doctor command (`env.doctor_command`, or one that [qargi finds](../flow/README.md));
- the same qargi: the version and the digest of its code are compared for every run;
- its signing key, `qargi marshal key init` (`credentials/marshal_ed25519`, mode 600, with its `.pub`);
- `qargi` on the `PATH` of a command that `ssh` starts without a terminal, and there the same locale and the same tools first on that `PATH` as the asking host has, as far as the doctor's lines and the tests depend on them;
- processes that outlive an ssh session (`KillUserProcesses` of logind), and temporary files and a runtime directory that do too: `qargi doctor` reports `remove-ipc`, and a user with lingering keeps `/run/user/UID` after the last session ends. The run uses that directory when the session names none, so that a test that needs it is not left out here.

Only the lead's side has the verb: in a member run it is refused with exit 2, and the member guard refuses the verb, its scripts and a write below `suite-remote/`.

A caller of the verb runs code as the user of this host, because it chooses the commit whose suite runs. Give the ssh key that may call it to nobody you would not give a shell.

## The request

```
qargi-suite 1 LEN          one line, LEN from 1 to 1048576
{...}                      LEN bytes of JSON
...                        the bundle, exactly as many bytes as the request says, when it names one
```

Every member is checked by its form, and a member that is missing or unknown is refused. Nothing of a request reaches a shell: names are arguments of `git`.

`{"op": "ask", ...}` reads only and writes nothing:

| Member | What it is |
| --- | --- |
| `project` | the project's name |
| `commit` | the full id of the commit asked about |
| `candidates` | up to 256 commit ids; the answer says which of them this host has |

`{"op": "run", ...}` starts a run and returns at once:

| Member | What it is |
| --- | --- |
| `project`, `name` | the project and the name of the feature (shown in the queue and kept in the history) |
| `commit`, `tree` | the exact commit and its tree |
| `command`, `environment_id` | the test command (or the identity of the gates) and the id of `verify.environment`, `null` when it is off; compared, never run |
| `refs` | what the clone of the run gets: `refs/remotes/origin/develop` and `refs/remotes/origin/master`, both always named, and any `refs/tags/NAME`, each with an object id, or `null` for a ref the asking host does not have |
| `doctor` | `{"command", "exit", "lines"}`: the project's doctor command at that commit on the asking host, its exit status and the lines it printed |
| `qargi` | `{"version", "code"}` of the asking host; `code` is the sha256 over one line `SHA256  PATH` for each file below `bin/` and `lib/` and for `VERSION`, sorted by path, without `__pycache__` and `*.pyc` |
| `queue_wait` | the bound of the wait for the slot in seconds, or `null` |
| `again` | `true` runs the commit again although its result is stored here |
| `nonce` | a new random value for each start (32 hex digits), which the document of the run repeats |
| `bundle` | `{"bytes", "sha256"}` of the `git bundle` that follows, or `null` when this host has every object |

## The answers

Each answer is one JSON object with `"qargi-suite": 1` and `answer`:

- `ask`: `principal` and `key` (the public half of the signing key, `null` without one), `qargi`, `project` (`stored`, `command`, `environment_id`, or `problem` when the project cannot be loaded), `held` (the candidates that a ref of the repository reaches) and `state`:
  - `none`: nothing is known of the commit;
  - `queued` or `running`, with `queue`: `place` (0 for the run that has the slot), `behind`, `seconds`, `expected_seconds` and `expected_approximate`, or `null` while the run is prepared;
  - `done`, with `document` (its exact text) and `signature`;
  - `gone`: the run ended without a result; `reason` is `{"code", "text"}` (for `doctor-differs` also `what`, `asked` and `found`: which part differs, the asking host's value and this host's), or `null` for a run that was killed.
- `started`, `running` (there is a run of this commit, whatever `again` says) or `done` (its result is stored here and `again` is not set; `ask` gives it).
- `refused`, with `code` and `text`; the exit status is 1 and standard error has the refusal [`suite-serve-refused`](refusals.md#suite-serve-refused). Nothing was run.

The host judges nothing: a stored result is given as it is, and whether it counts, or whether the commit is to run again, the asking host decides.

## The run

1. The project is loaded as `feature verify` loads it, and the command, the environment id and the qargi must equal the request's.
2. One directory belongs to each commit, and one run. A request for a commit that is being run is answered `running`.
3. A stored result is removed, so that no older result stands once a new run was asked for. The bundle must have the length and the digest named and pass `git bundle verify`, and the signing key must sign a constant text: a run whose result could not be signed is not started.
4. The clone is made from the project's repository (`git clone` of its path: the objects are linked, or copied where they cannot be, as when the state and the repository are on two file systems), which is only read; what its own git configuration sets is not in the clone. Its remote and every ref go; the bundle is fetched with object checks on and hooks off; the refs that the request names are set to the values it names, and no others. The commit and its tree, read without replace objects, must be the ones asked.
5. The run starts in a session of its own, without the descriptors of the ssh connection and without the variables that ssh set, and the verb answers `started`.

The run then checks out the commit and runs the doctor command there. Each run of the doctor has a checkout of its own that is removed after it, and the suite starts in a new one: what a doctor leaves behind (a build directory, bytecode) is not in the commit, so the suite does not find it. A command, line or exit status that differs from the asking host's ends it (`doctor-differs`) before it takes a place in the queue. It waits its turn, runs the doctor again when it has the slot, since a tool may have been updated in the meantime, and then runs the suite. A doctor that is meant for this prints the same lines each time, without a time or a path, and names every tool that the tests branch on.

A pass and a fail both leave a document. A run that ends in another way (a refusal of the launcher, the bound of the queue, a signal) leaves its reason. Nothing is concluded from a log.

## The document

The document is one line of JSON, sorted, in ASCII, of at most 1 MiB: the record of the run as `feature verify` keeps it (`sha`, `tree`, `result`, `at`, `command`, `seconds`, `mode`, `run`, and `gates`, `environment` and [`skips`](skip-report.md) when there are any) with `nonce` (the one of the request), `project`, `doctor` (the lines of the second run), `host` (`principal`, `qargi`), `refs`, `failing_tests` (at most 200 names of a failed run) and `failing_total`. The signature is an SSH signature over its exact bytes in the namespace `qargi-suite-run/1`, by the key that `ask` names. `qargi marshal signers add --suite` is how the owner of the asking host [accepts that key](../flow/marshal.md).

There is no document (and the reason says why) when it would be larger than 1 MiB, which means a skip report or a doctor with too many lines, or when the qargi of this host changed while the run was going on.

## Files

| What | Where |
| --- | --- |
| the directory of a commit (mode 700) | `$QARGI_STATE/suite-remote/PROJECT/COMMIT/` |
| the result | `document`, `signature` |
| a run that ended without a result | `request.json`, `reason.json`, `output`, `errors` |
| while the run goes on | also `lock/`, `clone/`, `bundle`, and `checkout` while there is a checkout |
| the log of the suite | `$QARGI_STATE/suite-logs/PROJECT.remote-COMMIT12.log`, with its gate list, launcher reports and skip reports beside it |

The clone, the bundle and the checkout are removed when the run ends, and by the next run of the commit after a run that was killed: `checkout` holds the path of the checkout from before it is made; while the run waits in the queue it has none, and there is no such file. A checkout with something in it that this user may not remove stays, with a warning, and stays named in `checkout`. The results stay: nothing removes them, and `rm -r` of the directory of a commit without a run is safe. A lead-state bundle does not carry them.

`qargi suite status` shows the run with the verb `suite serve` and the name of the feature. `qargi history` on this host has it as a `feature verify` of this host.
