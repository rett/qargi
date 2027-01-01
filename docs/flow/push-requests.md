# Push requests

A lead normally pushes to origin itself. A lead whose session has no way to origin (a sandbox without credentials, for example)
cannot. It writes a request instead: one small file in a commit on a branch of its own. A program outside the session collects that
branch, checks the request, pushes, and puts its answer as a file into a directory that the session can read, the mailbox.

qargi writes the requests and reads the answers. The program outside is not part of qargi; this page is what it has to agree on.
The form, the words and the limits are data, in `lib/push-request.json`.

## Set up

```
qargi project set PROJECT push_request '{"mailbox": "/path/mailbox", "project": "app", "role": "lead"}'
```

| Key of the answer `push_request` | Meaning | Default |
|---|---|---|
| `mailbox` | the absolute path of the directory where the answers arrive | none, needed |
| `project`, `role` | the project and the role that the program writes in the answers to this lead, letter for letter | none, needed |
| `branch` | the request branch, a plain name such as the default | `push/requests` |
| `next` | the branch where a merge into develop waits until origin has it; the program collects the merge there | `push/develop-next` |
| `result` | the word in the name of an answer file, `NUMBER-WORD-NONCE.txt` | `result` |
| `owner_first` | the paths that only the owner changes at origin, as a list of paths and patterns | `["/.github/"]` |

An entry of `owner_first` with a slash at its start or within it is a path from the root of the repository (`/lib/run.sh`, `/bin/`); one without
is a name at any depth (`Makefile`, `*.mk`, `*.service`). What lies below a directory of that name belongs to it, whether the entry ends
with a slash or not. `*`, `?` and `[ab]` stand for characters other than a slash; `**`, a backslash and a leading `!` are refused.

Without the answer, or one of the three that are needed, every verb refuses (`push-request-unset`). `qargi project validate` checks its
form. A member cannot set it, and cannot run the verbs. `qargi import` and `qargi lead state import` neither bring it in nor change it:
another machine has its own mailbox. Set `branches.push_features` to `never` in such a project, so that no other verb tries to push a feature.

Two settings contradict `push_request`; `project validate` and `feature finish` refuse them (`finish-request-setting`):
`branches.push_develop` `false`, which says that develop stays here, and a shared marshal, which writes to origin on nearly every action.
With `push_request`, `feature finish` never pushes, and `push_develop` `true` or unset is not read.

The mailbox has to be read-only inside the session, for the lead and for the members: qargi believes a file there that has the form and
names a request that was made here. Nothing in qargi keeps a program that can write there from putting an answer into it.

## The verbs

```
qargi push-request feature NAME       # ask for the push of feature/NAME as it stands
qargi push-request develop NAME       # the push of the merge of feature NAME into develop; feature finish calls it
qargi push-request answer [BRANCH]    # what came back, and what to do next
qargi push-request looked BRANCH      # a person looked at origin after an unclear answer
```

The order for one feature: `feature verify`, `feature review`, `push-request feature`, wait for `run-passed`, then `feature finish` twice:
once to make the merge and request it, and once more when the answer has come. `push-request develop` by hand is needed only to send a
request again.

## The finish in two halves

`qargi feature finish NAME` begins with all its usual checks, the plan and the conditions of a
[finish without your words](git-flow.md#without-your-words). It needs besides:

- an answer that the feature was pushed at exactly this head and that its run passed;
- develop here exactly where origin's is known to be, by the last answered push or `refs/remotes/origin/develop` (`finish-request-base`).
  Origin is not asked: the program outside compares, and answers `origin-moved` when it differs;
- no other finish that waits (`develop-next-busy`), and no failed run of develop (`develop-run-failed`).

The **first half** makes the merge, puts it on the branch `next`, requests it and stops. develop, the feature branch, its review and its
pass stay as they are. The message of the merge is `Merge branch 'feature/NAME' into develop`, with the proof line when the plan showed
one. qargi sets it, as the one git writes would name the branch `next` in public; a merge whose message a hook changed is made again.

The **second half** is the same command. It needs no plan token and no new yes: it is the same act. It reads the answer:

| Answer | The finish |
|---|---|
| `pushed`, or `origin-moved` with the merge at origin | lands: develop here goes forward to the merge, then the branch, the records and the audit line, and `next` is removed |
| `shape`, `not-forward`, and `scan` with `secret-found`, `name-found` or `encoding` | drops the merge (exit 1): `next` is removed, nothing else has changed |
| `tip-moved`, `malformed` | sends a new request for the same merge |
| `origin-moved` with another commit | waits until that commit is here; then lands when it holds the merge, else drops it |
| any other word that may still change, or no answer | stays open; `qargi push-request develop NAME --commit MERGE` sends the same request again |
| `run-failed` without `pushed` | stays open (exit 4) until a person has looked at origin: only a merge that was pushed has a run |
| `not-supported` | stays open and sends nothing |
| `unclear`, a word or a file that cannot be read | stays open (exit 4) until a person has looked at origin |

A request that goes out for the first time, or anew after `tip-moved` or `malformed`, is no reading of an answer. Before it the whole gate of
the first half runs again: the review, the whole-suite pass, the rules, the conditions, develop here and at origin, open runs. When the
gate does not hold, nothing is sent: the finish prints a plan token for the new words (with `--without-review` when a review is what
lacks), and `--give-up` leads out unless origin may hold the merge. `push-request develop` does not make such a request while the finish
waits. In a workspace that lacks the merge commit a dry run cannot check this gate and says so (exit 1); the real call makes the commit again.

The owner's words of the first half stand here for the failed conditions that its plan showed, letter for letter. They are not kept, and the
new request asks again, for

- every condition, when only `--dry-run` showed the plan. Where the words shall last, show the plan without `--dry-run` and ask with that one;
- a condition that an earlier plan with the same token did not show, or that began to fail after the plan;
- a condition that could not be checked, each time;
- lines that the suite did not run, when they are others than those of the words.

- **Nothing is dropped on a doubt.** Origin may hold the merge after `unclear` (also when somebody looked), after a word about its run while
  no `pushed` came, after answers that contradict each other, and after a file that cannot be read, also once that file is gone. From
  then on no later word drops the merge, `--give-up` is refused, and only three things end the finish: a `pushed`, origin's develop
  brought in with the merge, or the words of a person who looked. A `pushed` that comes late lands it. The doubt from a file that cannot
  be read ends by itself only when that very file can be read. The same answer sent again under another number does not end it: a person
  has to look at origin.
- **The mailbox is gone or was moved.** Then no answer can be read, and every way to go on is refused (`push-request-mailbox`), as is a
  change of `push_request.mailbox`: a directory without an answer that came before could let a merge be dropped that origin holds. Put the
  directory back at its path, with its files. When it is gone for good, make an empty one at that path. Its answers are lost, so before
  any other call a person looks at origin and ends the finish with `--origin-has` or `--origin-lacks`. After that the path can be changed.
- **A person looked.** `feature finish NAME --origin-has` lands the merge, `--origin-lacks` drops it. Each prints a plan token and takes
  `--approved` with the words of the person who looked.
- **Giving up.** `feature finish NAME --give-up` drops a merge that was never requested. A request that is still open outside has to be
  closed first: qargi puts another commit on `next` and sends the old request once more. After the answer `tip-moved` the next
  `feature finish NAME` drops the merge; when origin took it before, it lands.
- **A failed run of develop.** After `pushed`, a `run-failed` undoes nothing. The start of every session shows it, and no other feature is
  finished until it is mended, on a feature that contains the merge and is finished with `--fixes-develop`. That takes the usual review and
  tests and no question to the owner, who gets a report. qargi cannot tell whether the feature mends anything. When develop was mended at
  origin by hand, sync, and finish the next feature with `--fixes-develop` although it mends nothing: the run of its merge is what counts. Once the run of a merge above the failed one has passed, the features go again.
- **Cut off.** The record of the finish (`STATE/finish-intent/`) says how far it is and holds the bytes of the merge commit, so the next
  call goes on from there. In a workspace that was made anew, where only the state survived, it makes the same commit again.
- **develop here moved meanwhile.** The finish never resets it. It names the commits that origin lacks and stays open (`develop-next-moved`).
- **Something else stands on `next`.** A merge that develop holds, or whose finish was closed, is explained and removed. Anything else is
  refused (`develop-next-unknown`) and never overwritten.

While a finish waits, `marshal claim`, `take` and `takeover` of its feature are refused, whatever its lease says, and so are
`project set` and `unset` of `push_request` or a part of it (and `project init --force` with another one). The handoff, `feature
list`, `feature status` and the start of a session name it. Another session completes it with the same command once the lease of the first is
stale; until then the marshal refuses it as for any feature. From then on anyone can also mark the feature finished in the marshal's records
by hand (`qargi marshal finish NAME`): that changes only the record, and the waiting finish stays open. `lead state export`,
and an upgrade to a version that does not know the record, are refused (`finish-request-waits`).

`push-request develop` takes a merge only when the last line of the ref journal about `next` is the one that `feature finish` writes for it
(the verb is `evidence` in `lib/push-request.json`). That line is the proof of the review, the owner's rules and the plan. A merge made
there by hand has none, nor does one that was dropped and put back (`push-request-no-finish`).

## The request branch

The request branch is written with git plumbing. The work tree, the index and `HEAD` are not touched, the branch is never checked out,
and it must never be merged: a commit that holds the folder of the requests is refused. Each move of it is in the ref journal, so an
open run of a member stays valid.

When a call dies between a move and its line, `qargi local verify` of such a run refuses, and names the cure:

- `qargi push-request answer`, or any other call of these verbs, writes the line.
- When the answer `push_request` was unset in between, set it again and make that call. For a branch that did not exist when the run
  began, `qargi ref note push/requests` does it too.

## The form of a request

The newest commit of the request branch counts. Its tree holds the folder `r` and nothing else:

- `r/NONCE.json`, one JSON object, at most 4 KiB, mode 100644. NONCE is 32 lower-case hex digits, new for each request.
- `r/NONCE.review.md`, optional, at most 64 KiB: a text for a reviewer (`--review FILE`).

| Key | `push-feature` | `push-develop` |
|---|---|---|
| `version` | 1 | 1 |
| `nonce` | the NONCE of the file name | the same |
| `kind` | `push-feature` | `push-develop` |
| `branch` | `feature/NAME` | `develop` |
| `old` | the commit origin has, in full, or `none` | the commit origin's develop has, in full |
| `new` | the commit to push, in full | the merge, in full |
| `head` | | the head of the feature, in full |
| `feature` | | `feature/NAME` |
| `members` | | optional, for a join: at most two commits in full (`--member`) |

An unknown, missing or doubled key makes a request invalid.

## What is checked before a request is written

A check that fails or cannot be made refuses the request, and no option waives one.

- The name after `feature/` has at most 63 characters.
- The branch stands exactly at `new`, and every commit is named in full and is in the repository.
- The push only moves the branch forward from `old`. A new feature branch contains origin's develop.
- No feature branch carries a merge of develop that origin does not have yet: that merge is sent first. This holds for develop here, for
  the branch `next`, and for the merge of every request of develop whose answer may still change or whose run failed.
- The paths of `owner_first` are exactly as origin's develop has them, and no commit to send changes them, also when a later one takes
  the change back. A change there goes out by the owner first.
- For develop: the branch `next` stands exactly at `new`; the ref journal has the `feature finish` that put it there; `new` has two
  parents, `old` and then `head`; `head` contains `old` and has the same files as the merge; the
  message of `new` begins with `Merge branch 'feature/NAME' into develop` and does not name `next`; `head` was requested as that feature, and
  the last answer about its run says that it passed.
- The whole suite passed at the head of the feature, with the tests and the environment as they are now, as `feature finish` needs it.
- The [secret scan](../members-and-providers/verification-lifecycle.md) of the commits to send passes, and that of the text of `--review`.
- No commit to send has an attribution line that the project refuses (`review.trailer_policy`), and none adds a draft of a pack below
  `.qargi-drafts/`. Every commit that origin lacks is read, also one that develop here holds already or that a later one takes back.
- No commit to send holds the path `r`, a symbolic link, a submodule, a file over 4 MiB, a file with the name of a credential store, or
  the start of a credential in a file, a path or a message. Every commit is read, not only the last.
- No other request is without an answer (`push-request-open`), and no answer to any request waits for a person
  (`push-request-unclear`). This is asked before the checks and again right before the write.

A feature request needs no review: nothing is merged by it. For develop it is the review that `feature finish` asked for, or
the owner's words for a finish without one (`--without-review`).

What origin has is what `refs/remotes/origin/` says and what an answer to a request made here says was pushed. The commits to send,
which are scanned, start there. A commit that an answer or `--old` merely names never shortens that range:

- `--old` for a feature sets the `old` of the request. When nothing else says that origin has it, the scan starts at origin's develop.
- When the last answer says that origin has the branch at a commit that is not in the repository, the feature is refused
  (`origin-unknown`); the other features are not. The way out: bring the commit in, or give what a person saw at origin with `--old`.
- For develop there is no such option. Bring in what origin has, so that `refs/remotes/origin/develop` stands there. In a session
  that cannot fetch, whoever runs the program outside supplies it, as a bundle for example.

qargi cannot check what only the outside knows: what origin holds at that moment, and what its own rules say.

## A second call for the same commit

qargi keeps every request in `STATE/push-requests/PROJECT/`, with the answers to it: the bytes that were sent in `NONCE.json`, the state and the
answers in `NONCE.state.json` and, when a review went with it, `NONCE.review.md`. What a second call for the same branch and commit
does depends on the last answer (the column "Again" in the table below):

- **same**, also when no answer came: it sends the kept file again, byte for byte, with the same nonce. The program outside knows the
  nonce. It answers what it noted, or tries again when the outcome was not final, and never pushes twice. `--commit SHA` does this
  after the branch moved on.
- **new**: the answer was final for that request. All checks are made anew, and a new request with a new nonce is written.
- **no**: no request can change the answer, so the call is refused (`push-request-final`). A commit whose run failed stays failed,
  under every branch name.

## The answers

An answer is one line of JSON in `MAILBOX/NUMBER-result-NONCE.txt`, at most 64 KiB. This NONCE belongs to the delivery, not to the
request: the key `request` holds the nonce of the request, and qargi matches on it. When `branch` or `new` differs from the kept request,
the file counts as malformed. The keys are `v` (1), `nonce`, `project`, `role`, `request`, `word`, `detail`, `branch`, `new`, `origin`,
`runs`, `failed`, `develop`, `develop_read_at` and `at`, all of them always there. Objects and lists are nested at most 16
deep. More than one answer may belong to a request; the one with the highest number counts, notes aside. When two have the same number
and differ in more than `nonce` and `at`, nobody knows which came last: a person has to look, and neither counts as a push or a passed
run. A failed run still counts as failed, and a run without a result still outweighs an earlier pass. A file whose content changed after it was read, or looked at, is a new answer with the same number.

An answer whose `project` or `role` is not that of `push_request` is not for this lead, also when it names a request made here: it proves
nothing, settles nothing and holds nothing back, and `push-request answer` shows it. When it names a request made here, one of the two
settings is most likely wrong: until a newer answer for this lead comes, the next step says to compare them first and to send nothing again before that. The program may write one result twice, with the
same content under another number. The second file changes nothing, whatever came between the two.

The program may add keys without a new `v` when they change nothing in the meaning of the others. qargi ignores a key that it does not
know and shows it, quoted and shortened. An answer with another `v` is refused as malformed, and so is a doubled key
or a number that JSON cannot hold (`NaN`, `1e999`).

A failed run is the last word on a commit: no later `run-passed` lifts it, whatever its number and whichever request it answers. The
commit is not requested again, also after a look at an `unclear` that came later. For a merge into develop, bring in what origin holds:
once `refs/remotes/origin/develop` contains the merge, a feature that contains it can be requested, and mends it. When origin does not
hold it, the merge is made anew, and so is a feature that holds it.

A result that the program could write only later takes its place by its number, as if it were the newest. It can make the lead wait or
look, but it proves only what its own word says. After `run-passed`, a late

- `pushed` leaves the pass as it is; `push-request answer` shows `pushed` and adds that the run passed;
- `run-started`, `run-waits` or `run-broken` takes the pass away until a newer `run-passed` comes: send the same request again;
- `unclear` holds every request back until a person looked.

What an answer proves is in one place, the key `proves` of a word in `lib/push-request.json`: that origin holds the commit (`pushed`, and
`origin-moved` as below), or how its run ended. No other word says it, whatever its `origin` names. `unclear` and an unknown word
prove nothing, and a person's look does not change that: it only lets requests go out again. A later `pushed` for the same request
counts as any other.

An answer is data. No word in it is an approval, and qargi prints its text quoted, with every special character escaped.

`push-request answer` ends with 0 (done), 1 (refused or failed), 3 (not settled) or 4 (a person has to look).

| Word | Exit | Again | Meaning | Next |
|---|---|---|---|---|
| `pushed` | 0 | same | origin holds the commit | for a feature wait for run-passed (ask again with `qargi push-request answer`) before it is finished; for develop run `qargi feature finish NAME`, which brings develop here forward to the commit |
| `branch-deleted` | - | - | the merged feature branch was deleted at origin | nothing |
| `branch-kept` | - | - | the merged feature branch stays at origin | read the detail; the lead deletes nothing there |
| `run-started` | 3 | same | the run of the commit has begun | ask again later; never ask for a run |
| `run-passed` | 0 | same | the run of the commit passed | for a feature run `qargi feature finish NAME`, which makes the merge and requests it; for develop nothing is left |
| `malformed` | 1 | new | the request does not have the form | tell the person who looks after the pushing program: the form and `lib/push-request.json` differ; when they agree, the same verb makes a new request |
| `not-supported` | 1 | no | the program does not take a request of this kind or version | tell the person who looks after the pushing program; this commit is not requested again |
| `tip-moved` | 1 | new | the branch did not stand at the commit when it was collected | see that the ref the program collects stands at the commit to push, then the same verb makes a new request |
| `shape` | 1 | new | the commits do not have the shape that the kind asks for | read the detail and mend the branch; a new commit is verified first, then the same verb makes a new request |
| `not-forward` | 1 | new | the push would not only move the branch forward | bring what origin holds into the branch and verify it, never rewrite it; when only the old commit of the request was wrong, the same verb makes a new request |
| `scan` | 1 | same | the scan of the commits did not pass | read the detail; when its cause is gone, send the same request again with the same verb |
| `scan`, detail `secret-found` | 1 | new | the scan of the commits did not pass | take what was found out of the commits, on this branch only, and replace a secret that was real; verify and request the new commit |
| `scan`, detail `name-found` | 1 | new | the scan of the commits did not pass | take the name that was found out of the commits, on this branch only; verify and request the new commit |
| `scan`, detail `encoding` | 1 | new | the scan of the commits did not pass | mend the text that the detail speaks of; verify and request the new commit |
| `origin-moved` | 1 | new | origin does not hold the old commit of the request | bring what origin holds into the repository; a branch that already contains it is requested again with the same verb, which makes a new request, any other is synced and verified first |
| `owner-first` | 1 | same | the commits change something that the owner has to send or allow first | tell the owner what the detail names; when they have sent or allowed it, send the same request again with the same verb |
| `no-run` | 1 | same | no run of the commit was found | tell the person who looks after the pushing program, never ask for a run; then send the same request again with the same verb |
| `run-failed` | 1 | no | the run of the commit failed | find the failure, mend it on the feature, verify it and request the new commit; this commit stays failed, under every branch name |
| `run-broken` | 1 | same | the run ended without a result of the tests | tell the person who looks after the pushing program, it says nothing about the commit; then send the same request again with the same verb |
| `run-waits` | 3 | same | the run of the commit has not ended | ask again later |
| `review-open` | 3 | same | a review on the other side has not ended | ask again later; the lead has nothing to do for it |
| `develop-open` | 3 | same | an earlier push of develop is not settled | wait until it is, then send the same request again |
| `unclear` | 4 | same, after a look | the program cannot tell whether origin took the commit | do not send it again: a person looks at origin first, then `qargi push-request looked` |
| `not-read` | 3 | same | the program could not read something that it needs | send the same request again later, and tell the person who looks after the program when it stays so |
| `stopped` | 3 | same | the program is stopped | tell the person who looks after it; send the same request again when it runs |

`branch-deleted` and `branch-kept` are notes on what became of the merged feature branch. They follow the answer to a request of develop
and name the feature branch and its head; with anything else, or for another request, such a file counts as malformed. They change
nothing: the exit code stays the one of the last other answer.

Two cases are read differently from their word:

- `origin-moved` with `origin` equal to our `new`: origin has the commit already. It counts as pushed (exit 0), but it says nothing about
  a run. For a feature the same verb makes a new request, whose answers do.
- A word that is not in the table, a file that is too large, is no regular file, is a link or does not have the form: never success. It
  is exit 4 while the request is not settled.

## After an unclear answer

Do not send the request again. A person looks at origin first. Then:

```
qargi push-request looked develop                                     # prints the answers in question and a plan token
qargi push-request looked develop --plan TOKEN --approved "the words of the person who looked"
```

Until then no request goes out, of whatever branch. The look covers exactly the answers shown; a later one needs a look of its
own. It sends nothing: run `push-request develop NAME` again after it. `looked` also closes a request that never got an answer, so
that another one can be made.

## Limits

- Only pushes of a feature branch and of a merge to develop can be asked for. Tags, releases, master and deleted branches cannot.
- Releases, tags and hotfixes are finished from a seat that can write to origin.
- `push-request answer` does not move `refs/remotes/origin/`, and it writes no line for origin into the ref journal: an answer is what a
  program said, not what git saw.
- An answer with no `request` (null) fits no request. `push-request answer` shows the newest three of those while the request
  has no answer of its own.
