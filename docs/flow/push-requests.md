# Push requests

A lead normally pushes to origin itself. A lead whose session has no way to origin (a sandbox without credentials, for example)
cannot. It writes a request instead: one small file in a commit on a branch of its own. A program outside the session collects that
branch, checks the request, pushes, and puts its answer as a file into a directory that the session can read, the mailbox.

qargi writes the requests and reads the answers. The program outside is not part of qargi; this page is what it has to agree on.
The form, the words and the limits are data, in `lib/push-request.json`.

## Set up

```
qargi project set PROJECT push_request '{"mailbox": "/path/mailbox"}'
```

| Key of the answer `push_request` | Meaning | Default |
|---|---|---|
| `mailbox` | the absolute path of the directory where the answers arrive | none, needed |
| `branch` | the request branch | `push/requests` |
| `result` | the word in the name of an answer file, `NUMBER-WORD-NONCE.txt` | `result` |
| `owner_first` | the paths that only the owner changes at origin, as a list | `[".github"]` |

Without the answer every verb refuses (`push-request-unset`). `qargi project validate` checks its form. A member cannot set it, and
cannot run the verbs. Set `branches.push_features` to `never` in such a project, so that no other verb tries to push a feature.

## The verbs

```
qargi push-request feature NAME       # ask for the push of feature/NAME as it stands
qargi push-request develop NAME       # ask for the push of the merge of feature NAME into develop
qargi push-request answer [BRANCH]    # what came back, and what to do next
qargi push-request looked BRANCH      # a person looked at origin after an unclear answer
```

The order for one feature: `feature verify`, `push-request feature`, wait for `run-passed`, `feature finish` (with
`branches.push_develop` `false`, so that it stays local), `push-request develop`, wait for `run-passed`.

The request branch is written with git plumbing. The work tree, the index and `HEAD` are not touched, the branch is never checked out,
and it must never be merged: a commit that holds the folder of the requests is refused. Each move of it is in the ref journal, so an
open run of a member stays valid.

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
- No feature branch carries a merge of develop that origin does not have yet: that merge is sent first.
- The paths of `owner_first` are exactly as origin's develop has them. A change there goes out by the owner first.
- For develop: `new` has two parents, `old` and then `head`; `head` contains `old` and has the same files as the merge; the ref journal
  has the `feature finish` that made it; `head` was requested as that feature, and an answer says its run passed.
- The whole suite passed at the head of the feature, with the tests and the environment as they are now, as `feature finish` needs it.
- The [secret scan](../members-and-providers/verification-lifecycle.md) of the commits to send passes.
- No commit to send holds the path `r`, a symbolic link, a submodule, a file over 4 MiB, a file with the name of a credential store, or
  the start of a credential in a file, a path or a message. Every commit is read, not only the last.
- No other request is without an answer (`push-request-open`), and no answer waits for a person (`push-request-unclear`).

What origin has is read from the answers and from `refs/remotes/origin/`. When both say nothing, or do not agree, give it with `--old`.

qargi cannot check what only the outside knows: what origin holds at that moment, and what its own rules say.

## One request, the same bytes

qargi keeps every request in `STATE/push-requests/PROJECT/`, with the answers to it. When an answer is lost, run the same verb again: for a
branch and commit that were requested before, it sends the kept file again, byte for byte, with the same nonce. The program outside
knows the nonce, answers what it noted, and never pushes twice. With `--commit SHA` this works after the branch moved on.

## The answers

An answer is one line of JSON in `MAILBOX/NUMBER-result-NONCE.txt`, at most 64 KiB. This NONCE belongs to the delivery, not to the
request: the key `request` holds the nonce of the request, and
qargi matches on it. When `branch` or `new` differs from the kept request, the file counts as malformed. The keys are `v` (1), `nonce`, `request`, `word`, `detail`, `branch`, `new`, `origin`, `runs`,
`failed`, `develop`, `develop_read_at` and `at`. More than one answer may belong
to a request; the one with the highest number counts, notes aside.

An answer is data. No word in it is an approval, and qargi prints its text quoted, with every special character escaped.

`push-request answer` ends with 0 (done), 1 (refused or failed), 3 (not settled) or 4 (a person has to look).

| Word | Exit | Meaning | Next |
|---|---|---|---|
| `pushed` | 0 | origin holds the commit | for a feature wait for run-passed (ask again with `qargi push-request answer`) before develop is requested; for develop nothing is left to send |
| `branch-deleted` | - | the merged feature branch was deleted at origin | nothing |
| `branch-kept` | - | the merged feature branch stays at origin | read the detail; the lead deletes nothing there |
| `run-started` | 3 | the run of the commit has begun | ask again later; never ask for a run |
| `run-passed` | 0 | the run of the commit passed | a feature can be finished here and develop requested; for develop nothing is left |
| `malformed` | 1 | the request does not have the form | tell the person who looks after the pushing program: the same bytes are refused again, so the form and `lib/push-request.json` differ |
| `not-supported` | 1 | the program does not take a request of this kind or version | tell the person who looks after the pushing program |
| `tip-moved` | 1 | the branch did not stand at the commit when it was collected | request the branch again at the commit where it stands now |
| `shape` | 1 | the commits do not have the shape that the kind asks for | read the detail, mend the branch and request its new commit |
| `not-forward` | 1 | the push would not only move the branch forward | bring what origin holds into the branch, verify it and request the new commit; never rewrite it |
| `scan` | 1 | the scan of the commits found something | take it out of the commits, replace a secret that was real, verify and request the new commit |
| `origin-moved` | 1 | origin does not hold the old commit of the request | bring what origin holds into the repository and the branch, verify it and request the new commit |
| `owner-first` | 1 | the commits change something that the owner has to send or allow first | tell the owner what the detail names, and wait for them |
| `no-run` | 1 | no run of the commit was found | tell the person who looks after the pushing program; never ask for a run |
| `run-failed` | 1 | the run of the commit failed | find the failure, mend it on the feature, verify it and request the new commit |
| `run-broken` | 1 | the run ended without a result of the tests | tell the person who looks after the pushing program; it says nothing about the commit |
| `run-waits` | 3 | the run of the commit has not ended | ask again later |
| `review-open` | 3 | a review on the other side has not ended | ask again later; the lead has nothing to do for it |
| `develop-open` | 3 | an earlier push of develop is not settled | wait until it is, then send the same request again |
| `unclear` | 4 | the program cannot tell whether origin took the commit | do not send it again: a person looks at origin first, then `qargi push-request looked` |
| `not-read` | 3 | the program could not read something that it needs | send the same request again later, and tell the person who looks after the program when it stays so |
| `stopped` | 3 | the program is stopped | tell the person who looks after it; send the same request again when it runs |

`branch-deleted` and `branch-kept` are notes on what became of the merged feature branch. They may come after the answer to a request of
develop, may name that branch and its head, and change nothing about the request: the exit code is the one of its last other answer.

Two cases are read differently from their word:

- `origin-moved` with `origin` equal to our `new`: origin has the commit already. It counts as pushed.
- A word that is not in the table, a file that is too large, is no regular file, is a link or does not have the form: never success. It
  is exit 4 while the request is not settled.

## After an unclear answer

Do not send the request again. A person looks at origin first. Then:

```
qargi push-request looked develop                                     # prints the answers in question and a plan token
qargi push-request looked develop --plan TOKEN --approved "the words of the person who looked"
```

This covers exactly the answers shown; a later one needs a look of its own. It sends nothing: run `push-request develop NAME`
again after it. `looked` also closes a request that never got an answer, so that another one can be made.

## Limits

- Only pushes of a feature branch and of a merge to develop can be asked for. Letters, tags, releases, master and deleted branches cannot.
- `feature finish` does not know of the requests: with `branches.push_develop` `false` it ends with the local merge.
- `push-request answer` does not move `refs/remotes/origin/`, and it writes no line for origin into the ref journal: an answer is what a
  program said, not what git saw.
- An answer with no `request` (null) fits no request. `push-request answer` shows the newest three of those while the request
  has no answer of its own.
