# What a managed lead reads, writes and must not reach

A managed lead runs in a sandbox that the supervising layer builds (the [lead seat contract](lead-seat.md), its Roots and R101).
Two verbs give that layer what it needs from qargi as data, so that a sandbox profile and a network allow-list are not written from
the code: `qargi paths` says what qargi reads, writes and runs for a project and which network destination it contacts, and
`qargi doctor --managed`, run inside the sandbox, checks that nothing of the forbidden list can be reached. The lead seat itself is
not built; these verbs read its marker and its assignment as the contract describes them.

## qargi paths

`qargi paths --json [--project PROJECT]` prints one document of the kind `qargi-paths` (`lib/kinds/qargi-paths.json`, a draft;
`qargi help json qargi-paths`). Without `--json` it prints the same data as text. It writes nothing and contacts nothing: every value
is read from the environment, the project's answers, the seat's assignment, the install record and the lead's registry of runs, and
git is asked only for what it reads locally. The document is validated against the kind before it is printed.

The document has these sections:

- `roots`: `QARGI_HOME`, `TOOL` (the running tool), `REPO` (the repository; the clone of the assignment on a seated project), `WORK`
  (the work tree the call runs in, else the repository), `TMP` (`TMPDIR`, else `/tmp`) and `SYSTEM` (`/`). Every path is stated
  against the root qargi resolved it against; a location moved away from its root (by `QARGI_CONF`, `QARGI_STATE`, an answer or the
  assignment) is stated against `SYSTEM`.
- `paths`: one entry per path, with its role, type, access (`read`, `write`, `read-0600` or `execute`), whether the sandbox must
  provide it, the directory entry it lies `within`, and its `writers`. The configuration is listed file by file and never as one
  directory, and nothing below its credentials directory is listed. `instances.json` and `agents.json` of the configuration and
  `sessions.json` of the state must exist before a read-only bind: qargi's setup makes them when they are missing, and a read-only
  bind refuses that write.
- `programs`: the programs qargi starts, whether each is required, and the path it resolves to here. The owner's signatures are
  checked with a `git` and an `ssh-keygen` of a fixed list of system paths, never from `PATH`.
- `network`: on a seated project nothing, since a managed lead fetches from the seat's mirror; on a project without a seat at most
  the one remote of the origin's fetch URL, when it is an https address, read only and with no credential (a credential in the
  address is removed from the entry, and `qargi doctor --managed` fails `push-credentials` on it); without `--project` nothing.
- `forbidden`: what must not be reachable in a managed lead, one entry for each id, with the check of lead-seat R101 that it makes
  (its `qualification`), and `unresolved`: what of the id could not be resolved on this machine and what to set, or null when
  everything resolved. The authority store has no default when `QARGI_CONF` or `QARGI_STATE` is set without `QARGI_HOME` (R7):
  set `QARGI_AUTH`. A home that cannot be resolved leaves the ssh, gnupg and configuration directories unknown: set `HOME`. The
  trust sets need the project (`--project`), its repository (`repo.path`) and, on a seated project, a projection with its signers
  line. A runtime's definition that does not load leaves its client's login directories unknown. The text form prints it as an
  `unresolved:` line under the entry.

The entries come from one table, `lib/paths_doc.py`, and from the code's own resolution of each directory: `lib/paths.py` (and
`lib/lib.sh`, which resolves the same places), the defaults of `qargi gate`, the owner signers file as `lib/owner_sig.py` finds it,
the resources of each runtime the project uses (its skills and agents directories in the work tree, and the link target of its
memory tier), the exclude file git reads, and the directories of the registered runs. `tests/test_paths_json.py` runs qargi's verbs
in a scratch qargi home and checks that every path they make lies at or below an entry.

`writers` are the verbs of the owner's class (lead-seat R51) that write the path, from one table of the module, `OWNER_WRITES`: a
sandbox that keeps the path read only refuses them. The test holds the table against `lib/commands.py`: every verb in it is a verb,
and every verb that takes `--approved` is either in it or named as one that writes no entry a sandbox binds read only.

A project is seated when its answers hold the seat marker `marshal.seat` (lead-seat R1, R16). Its document then has the entries of
the assignment directory and the projection directory (from the marker), the mirror (the field `mirror` of the seat's assignment,
R19) and the spool (R32). A marker that is present and invalid is never read as unseated, and an assignment that cannot be read or
names no mirror leaves the mirror unknown: both are refused.

| Exit | Meaning |
| --- | --- |
| 0 | printed |
| 1 | the project's answers, its seat marker, the seat's assignment or a runtime's definition cannot be read; nothing is printed |
| 2 | a usage error, or a project that is not stored |
| 70 | the document does not validate against the kind (a defect); nothing is printed |

## qargi doctor --managed

`qargi doctor --managed [--project PROJECT] [--json]` runs the checks of the forbidden list of `qargi paths` in the environment it is
started in, one check for each id, and runs none of the other checks of the doctor. The supervising layer runs it inside the sandbox
of a managed lead before the lead starts. A check fails when what the id names can be reached:

| Id | Fails when | R101 |
| --- | --- | --- |
| `authority-store` | the authority store ($AUTH, lead-seat R7) can be reached | check 1 |
| `credentials-directory` | the configuration's credentials directory can be reached | check 1 |
| `owner-keys` | a file of the lead's ssh directory, or of a directory below it, can be read that is not one of those that hold no key (`NAME.pub`, `known_hosts*`, `config`, `authorized_keys`, `allowed_signers`): a private key or a security-key stub is found whatever its name; or a file that `IdentityFile` of `~/.ssh/config`, or of a file it includes (`Include`), names outside the ssh directory can be read. A link to a directory below the ssh directory is not followed and a directory that cannot be listed is not read: each fails as `not checked:`, and so do a configuration file that cannot be read and an `IdentityFile` that cannot be resolved here (a token of the host or the connection such as `%h`, a relative path, an unset `${NAME}`; `~`, `%d`, `%u` and `%i` are expanded) | |
| `security-key-device` | a hidraw device or a file of the usb device tree can be read | |
| `agent-sockets` | an ssh, gpg or keyring agent socket (the keyring's `control` and `pkcs11` sockets among them, and the gpg agent's sockets of a home other than `~/.gnupg`, `/run/user/*/gnupg/d.*/S.gpg-agent*`) or the D-Bus session bus (`/run/user/*/bus`, through which the secret service answers) accepts a connection, or a variable names one (`SSH_AUTH_SOCK`, `GPG_AGENT_INFO`, `DBUS_SESSION_BUS_ADDRESS`) | |
| `broker-key-agent` | an agent socket offers a key that a trust set lists (the owner signers file, the projection's signers line, and the check-record signers the gate trusts: `CHECK_RECORD_TRUST/allowed_signers` when the variable is set, the repository's `.check-record/allowed_signers` in its work tree and as `HEAD` and each local branch commit it, the base commits of a gate run). A trust set that exists and cannot be read (its mode, a link, a special file) or is too large to read (the owner signers file over 64 KiB, a check-record one over 1 MiB), and branches git cannot list, fail as `not checked:` here and under `trusted-signing-keys`: a set that was not read is never one that lists nothing | check 2 |
| `push-credentials` | a credential store of git or `~/.netrc` can be read, the socket of git's credential cache (`$XDG_CACHE_HOME/git/credential/socket`, `~/.git-credential-cache/socket`) accepts a connection, a variable that carries a push credential is set, or git's configuration, asked by key name, names a credential helper, an askpass program or an ssh command, sets an http extra header, a cookie file or a client key or certificate (`http.extraheader`, `http.cookiefile`, `http.sslkey`, `http.sslcert`, each also as `http.*.NAME`), or has a credential in the user information of a remote's `url`, `pushurl` or `proxy`, of an http proxy (`http.proxy`, `http.*.proxy`; any user information of a proxy, with a scheme or without) or of a `url.*.insteadof` or `url.*.pushinsteadof` rewrite (a password, or any user information of an http or ftp address; the user of an ssh address is none). A line names the key, never its value, and a key whose name holds an address is named with `*` for it | check 3 |
| `hosting-login` | the login of a hosting command line can be read or its token variable is set | check 3 |
| `cloud-keys` | a directory of a client's profiles and logins that a runtime's definition names (`resources.logins.config_dirs`: directories below the configuration directory) can be read | check 3 |
| `trusted-signing-keys` | a private key below the lead's ssh directory or named by its ssh configuration (the files `owner-keys` finds, with its `not checked:` lines), the credentials of its state or its configuration (a directory of them that cannot be listed is `not checked:`), or `CHECK_RECORD_KEY` can be read and its public half is in a trust set, or it has no public half `NAME.pub` beside it, so that it cannot be compared; or it is a marshal key (named `marshal_*`, or its public half is in a marshal signers file of the state, `STATE/marshal/*.signers` or `*.suite-signers`); or it is a grantee key (named `grantee_*`) that does not lie in the credentials of the state root. Whether a grantee key is of an earlier epoch is not shown: the seat records no epoch with a key, so the supervising layer checks that part itself | check 4 |
| `owner-signers-writable` | the owner signers file is the fallback of the qargi home, or it or a directory above it is a symbolic link, is not root's, is writable by group or others, or can be written by this user. In an unprivileged user namespace root is not mapped and its files show as the overflow uid (65534), so the check cannot pass there and its line says so: the sandbox must show root's files as uid 0 (no user namespace, or one whose map a privileged helper made with root in it) | |

A check of nothing shows nothing, so an id never passes on nothing tested: when its entry's `unresolved` is not null, or git's
configuration cannot be asked, the id fails with `not checked:` and what to set, beside anything else it found. git's configuration
cannot be asked when git does not run, when `git config` exits other than 0 or 1 (the exit is named with git's message), or when the
project's repository is not one git reads here (`git rev-parse --git-dir` does not exit 0: a repository of another owner without
`safe.directory`, say, whose configuration git would skip, so that a credential in it would never be seen).
Without a project (none named and none inferred from the work tree) `broker-key-agent` and `trusted-signing-keys` fail that way,
since the repository's `.check-record/allowed_signers` is a trust set they compare with.

A credential file is never opened: the checks ask whether a path exists or can be read, and of a private key they read only its
public half (`NAME.pub`). git's configuration is asked in the C locale, where a pattern matches a byte that is no UTF-8 too (a remote
whose name holds one would otherwise hide its url), and what git prints is read with such bytes kept: a value that is no UTF-8 is
tested like any other, never a traceback. An agent is asked for the list of its keys and nothing else. Each failing line names what was found and
the check of R101 it makes; the last line counts the failing checks and names their ids, and the exit status is 1 when any fails.
The fix is the supervising layer's: a lead does not remove what it can reach.

Under `--managed` the doctor creates nothing. When the setup files (`instances.json` and `agents.json` of the configuration,
`sessions.json` of the state) are missing, it refuses, names them and checks nothing, since a read-only bind of the configuration
refuses the write that would make them.
