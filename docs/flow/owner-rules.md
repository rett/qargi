# The owner's rules

What the owner of the projects decided once and for good is kept by qargi, outside every repository and every session, so that it need not be said
again when a session starts. `qargi prefs show` prints the rules in effect and where each comes from; `qargi help prefs` describes the verbs. Without
any rule stored the built-in ones hold, and a new project needs no set-up talk: questions are mainly about design, put as multiple choice and
collected; what its verb needs no words for runs by itself once its checks pass.

## The keys

The keys, their values and their order are data: `lib/preferences.json`.

| Key | Followed by | Values | Built in | For | Asks less, not set, asks more |
|---|---|---|---|---|---|
| `questions` | told to the session | `choices`, `chat` | `choices` | person, project | style |
| `wording` | told to the session | `default`, `plain` | `default` | person, project | style |
| `autonomy` | held for a finish and an upgrade, told for the rest | `act`, `ask` | `act` | person, project | `act`, not set, `ask` |
| `finish` | held by the verb | `auto`, `ask` | `auto` | person, project | `auto`, not set, `ask` |
| `upgrade` | held by the verb | `auto`, `ask` | `auto` | person | `auto`, not set, `ask` |
| `upgrade_signed` | held by the verb | `any`, `required` | `any` | person | `any`, not set, `required` |
| `always_ask` | held by every verb on it | verbs that `qargi help approvals` names, at most 40 | none | person, project | a word added asks more, a word gone asks less |
| `ask_paths` | held by a finish | path patterns without blanks, at most 20 | none | person, project | a word added asks more, a word gone asks less |
| `note` | told to the session | two lines of 100 characters | none | person, project | no order: every change counts as less |
| `away` | told to the session | a time, at most 60 days ahead | none | person | style: a question waits, none goes away |

Held means that a verb refuses what the rule does not allow. Told means that the session gets the rule as text at its start, and nothing checks that it follows it. `qargi prefs show` says it for each key.
`autonomy` is both. With `ask`, `qargi feature finish` and `qargi upgrade` take your words; every other verb runs as before, and the session is only told to ask you first. To have a verb refuse without your words, put it on `always_ask`.

The project's value wins over the person's, and the person's over the built-in one. Lists and notes add up.

`qargi feature finish` reads `finish`, `autonomy` and `ask_paths`, the strictest over the person and every stored project of the repository. With `finish` at `auto` and
`autonomy` at `act` a finish goes without the owner's words when its other conditions hold ([Without your words](git-flow.md#without-your-words)); with either at `ask`, or when the
feature changes a path that `ask_paths` names, it takes them. A pattern names a path, everything under a directory, or, without a slash, a file or directory of that name anywhere; `*` stands for any text, a slash included,
`?` for one character and `[ab]` for one of those in it. A path as it is written always names itself, brackets included (`app/[id]/page.tsx`). `**` is no more than `*`, so `docs/**/x.md` does not name `docs/x.md`; `**/x.md` names every `x.md`.
`/`, `./` and other patterns of dots and slashes name nothing and are refused: for every path there is `finish=ask`.

`always_ask` holds for every verb, at the one place all of them pass (`lib/always_ask.py`, called by `bin/qargi`). A verb on the list that runs without the owner's words, in whole or in one
form, is refused without them (`always-ask`, exit 1, nothing was run). A form that is a word of its own (`history repair`) is found wherever the word is. The verb is the one that was called: what it runs itself on the way is not judged again. With `--approved WORDS` it runs, and the words are a line `always-ask` of the audit log when the verb
does not record them itself. Only the plan of a verb that shows one first, a dry run and the help pass without words. The lists of the person, of each project that the call names and of those that hold the current directory count.
A rules file that cannot be read could name any verb, so until it is repaired every such verb is refused without words. The verbs that ask by themselves (`qargi help approvals`) are not touched, and a member's run is judged by its guard.
The start text of a session names the entries.

`qargi upgrade` reads `upgrade`, `upgrade_signed` and the `autonomy` of the person. With `upgrade` at `auto` and `autonomy` at `act` an upgrade goes without the
owner's words when its other conditions hold ([Without your words](../install-and-upgrade/README.md#without-your-words)); with either at `ask` each one takes them.
The `autonomy` of a project does not count there, since the tool is one for every project. With `upgrade_signed` at `required` an upgrade goes
only to a tag with a valid signature of a key of the [owner signers file](../reference/owner-signers.md); anything else is refused, with words too, and the way out is
to change the rule.

## Who stores what

A lead stores a rule after the owner said it in the chat, when the rule makes qargi ask more or is about style. A change that can make qargi ask less
is stored only after a yes at the owner's own terminal. Anywhere else it is refused (`prefs-terminal`, exit 2) with the command the owner runs.

- A choice has three steps: the loose value, not set, the strict value. A step down asks less, a step up asks more. "Not set" is in the middle because
  a loose value that is written down also wins over a strict one stored for the person later. So `unset` of a strict value asks less, and `finish=auto`
  for a project needs the terminal also when nothing changes on that day.
- What has no order counts as asking less: every change of a note, and the removal of a key that this version does not know. A sentence can permit
  anything ("releases are approved"), and qargi cannot tell what it permits, so only the owner writes one, and the sessions are told that a note adds
  to the rules and takes no question away.
- A call stores all of its changes or none.
- A member's run is refused every verb of `qargi prefs` by the store itself (`member-lead-verb`, exit 2), whatever its guard does. A run that cannot
  be told from a member's counts as one.

The owner's own terminal is a terminal with no session above it: none of the processes above the call is a program of a runtime
(`lead_session.programs` of the definitions in `lib/providers/`), and none has a variable set that a runtime gives the commands of a session
(`lead_session.shell_markers`, and `QARGI_LEAD`, `QARGI_MEMBER_RUN`, `QARGI_NESTED`, `QARGI_ACTOR`). So a pseudo-terminal that a session makes is
refused. A terminal server that a session started is refused too: open another terminal. The refusal names the definition a mark comes from. A runtime pack that is not sealed or was changed is not used, but its
programs and variables still show a session. When a definition cannot be read at all, nothing can be told: the refusal names it and how to take it out.

## What reads as asked

A value of `autonomy`, `finish` or `upgrade` that this version does not know reads as `ask`, and one of `upgrade_signed` as `required`; `qargi upgrade` then names what is not understood and the command that takes it out. A file that cannot be read, an unknown key or an entry of a
list that is not understood could have held something that asks more, so all of them then read so. `qargi prefs show` names the defect. A write
to a file that cannot be read is refused; the file is left as it is.

## What a rule does not prove

- A rule is no approval of any one act. None passes a failed or missing check, and none shortens what is asked each time (`qargi help approvals`).
- It does not prove who stored it. A lead runs as the same user. It can write the file by hand, or start a process that is cut loose from its session.
  Each change made with `qargi prefs` has a line in the audit log (`prefs:set`) with the keys and which way they went, never the values, and a line
  for a change that asks less says that it was confirmed at the terminal. A change without a line was made another way.

## What was asked and what was not

`qargi report approvals [--days N] [--project P] [--json]` counts from the audit log and changes nothing. For each verb and project it gives the lines with the
owner's words, how many of those repeat words used before, and the lines without words. The words are never printed, nor a hash of them.

- A line is not a call: a verb can write several. The line that begins a finish and the second line of an upgrade that stopped are in no row. A finish that was begun with words
  and completed without them after it was cut off is one with words.
- Words repeat when an earlier line of the whole log has the same ones, of any verb and project. Lines less than a minute apart count as one call.
- For `feature finish` it says how many went without and with words, and how many were begun and not completed. The time from the passing suite run to the finish is
  "at most this long waiting", because the reviews are in it. For the finishes with words it counts the conditions that were not met ([Without your words](git-flow.md#without-your-words)),
  those that needed no words, those without a sign-off, and how many of these were given for a finish without a review (`--without-review`). Where the conditions could not be read, it says that the sign-off is not known. A line written before the finish named them is counted as one that does not say.
- A verb with at least 5 repeats that are at least half of its lines with words is named as a candidate for another class. The owner decides; nothing is changed.
- A damaged line is counted, named by its number and in no other count. A rotated log beside the file is named and not read.
- Not measured: how often a question was put and its first option taken, whether an answer changed the work, and what was done without qargi.

`qargi lead status` shows the rules in effect in short, and what was done without words since the last recorded start, resume or compaction of a session of the
project: its finishes, its pushes by verbs that need none, and the upgrades of qargi. When no start is recorded it covers the last 7 days and says so. It reads only
the last 4 MiB of the audit log and of the ref journal. The log is a record and no proof of consent: whoever writes it, or imports an archive, can add lines.

## How a session gets them

A runtime that runs qargi's start hook (`qargi hook session-start`) puts the rules before the session at a start, at a resume and after a compaction,
as the first thing of the start text. A runtime for which no start hook is known to work reads them with `qargi role card lead`, which prints the rules
and then the lead card; the lead skills tell the session to run it first. Which runtime is which is data: `lead_session` of its definition.
`qargi prefs show` prints that for each runtime, and when the rules were last given in the project and whether they have changed since. Cloud sessions,
members, and a session outside the repository of a stored project do not get them.
Real paths are compared, so a symbolic link to the repository counts as the repository, and a work tree of it counts as inside it when `repo.path` is the root of a
work tree. A second clone of the repository is another path: the start hook gives a session there nothing, and `qargi role card lead` gives it the rules for
every project alone. Store the clone as a project of its own, or work in a work tree.

When several stored projects hold the repository (the same path, or one inside the other), a session reads the strictest value of `autonomy`, `finish` and
`upgrade` over all of them, their lists and notes together, and of a key about style the value of the nearest project that stores one. The text names the
projects. So a second project stored for a repository takes no rule away.

When no stored project holds the repository, a session is usually given nothing. It is given the one strict line below when a stored project whose rules ask more has
lost its own repository: `repo.path` is gone, or is no repository any more. The line names that project. A repository whose remotes all have other URLs than the
project's `repo.url` is left alone, and so is a directory that is in no repository. When another stored project holds the repository, the line is given in place of
the rules of that project only when a remote has the `repo.url` of the lost one: a checkout moved by hand keeps the line, whatever is stored for its new place,
until the path of the lost project is corrected or the project is removed.

What the start text says runs by itself comes from the class table (`lib/approvals.json`), so it is what the verbs of the installed version do. A verb the table
does not class is not declared free. The text also names what is on the list of what is asked each time although its verb does not ask yet, so that the lead asks:
among them a change of `budget_cents`, linking or removing a skill or a tool, storing a whole answers file with `qargi project init`, and any push, and a
merge into a long-lived branch, made by hand with git. The project's `lead.push` grant covers only pushes of its branch pattern, never a merge. What a verb asks for by itself is not listed there but in
`qargi help approvals`. Verbs of one kind share one text in the table, so a new verb does not make the rules longer. The built-in rules take about 2000 characters
(a test keeps them under 2050), and with stored rules at most 4200; long lists are shortened with a count. The whole start text stays within the limit of the runtime (`lead_session.context_cap_chars`):
the open features and the memory tiers get what is left. A note that does not fit whole is cut to that room when 1000 characters of it fit, with a line that
says how long it is and where to read it, and is listed as not loaded otherwise. When the rules cannot be put together, one line tells the session to ask before every operation that
changes something others use.

## Another machine

`qargi export` puts the rules of the person and of the exported projects into the `config` part. `qargi import` takes them key by key against what is stored
there: what asks more or is about style comes in (mode `merge` keeps a choice that is stored there), a list gets the words it lacks, and what can ask less, and
every note, is left out with the command that stores it at the owner's terminal. An archive proves nobody's consent. A rule the archive lacks stays in every mode,
`replace` too. While the rules of a stored project ask more, an import neither changes its `repo.path` nor takes its answers away. A lead's bundle (`qargi lead state export`) does not carry them. A time of `away` more than 60 days ahead
is left out.

## A repository that moves

`repo.path` says whose sessions read the rules of a project. While the project has a rule whose loss makes qargi ask less, a change of it with `qargi project set`
or `unset` is refused with a plan token and takes the owner's words (`repo-path-unapproved`, exit 1); `qargi project init --force` keeps the stored path, and the
plan of `qargi project attach --force` says that the rules leave the old repository. Without such a rule a moved checkout is a plain command.

The checks (`test_command`, `gates`, `release.test_command`, `task_check.sandbox`) are compared too. A second project on a repository, stored with other checks, would be a way round
the ones the owner approved, so `project init`, `new` and `attach` refuse to store one (`check-answer-unapproved`): store it with the same checks, then change
them with `project set`, which takes the token and the words. `project set` or `unset` of `repo.path` or `repo` that brings a project with other checks onto the
repository takes them as well, in one plan with the rule above. Two paths are of one repository when their work trees share the git directory. A path that is no
repository yet is compared as a path. Two projects of one repository with different checks stay possible once the owner approved them.

## A project that is removed

`qargi project remove` takes the rules of the project away with it only when nothing in them asks more than the built-in rules do. Otherwise the file stays: a
session could else remove a project and store it again to be asked less. The plan says so and why, and a project stored again under the name has its rules. The
owner drops them at a terminal with `qargi prefs unset --project NAME KEY`, which works for a removed project too, as `qargi prefs show --project NAME` does.
The audit log names the keys that went (`prefs:remove`) or stayed (`prefs:kept`), never the values.

## The files

`~/.qargi/config/preferences/person.json` and `~/.qargi/config/preferences/projects/NAME.json` (mode 600, directories 700):
`{"schema": 1, "values": {KEY: {"value": V, "since": UTC}}}`. They are written under a lock and replaced whole.
