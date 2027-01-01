# The first task, step by step

You will see qargi take a task from an agent, catch a false report, and merge only what passed. It needs no account and no
network after the download. A prepared script stands in for the agent.

- [1. Install](#1-install)
- [2. Run the first task](#2-run-the-first-task)
- [3. What happened, line by line](#3-what-happened-line-by-line)
- [4. Why the first attempt was stopped](#4-why-the-first-attempt-was-stopped)
- [5. What this did not show](#5-what-this-did-not-show)
- [6. Words you will meet from here on](#6-words-you-will-meet-from-here-on)
- [7. Next](#7-next)

## 1. Install

You need Linux, git and python3. Run:

```sh
git clone https://github.com/rett/qargi && ./qargi/install.sh --user
```

The installer writes below your home directory and in the clone, and never calls `sudo` itself. To see first what it
would write, run `./qargi/install.sh --user --dry-run`. Keep the `qargi` directory: the command runs from it.

The installer ends with what to type next. A fresh machine may need more than one round. Each round is the same: type the
lines that the installer printed, then run `./qargi/install.sh --user` again.

1. First the packages. A tool marked `missing` is one that qargi needs and did not find. For Arch, Debian, Ubuntu and Fedora the
   installer prints one line that installs them.
2. Then `gitleaks`, on Debian and Ubuntu only. Their package is too old, so the installer prints two lines that download a
   release, check its checksum and put it into `~/.local/bin`, without root. It needs `python3` to print them, so on a machine
   that had none they come in the second round.
3. If it says that your `PATH` lacks `~/.local/bin`, type the `export` line it shows, and add it to the start file of your shell,
   `~/.bashrc` for bash. Without that it holds for one terminal only.
4. If it says that this machine does not let qargi set up its sandbox, do what it says under `to do`. Ubuntu 24.04 and
   most containers restrict the namespaces that the sandbox needs. On Ubuntu 24.04 these lines come with the packages, in the
   first round
   ([what to do there](../install-and-upgrade/README.md#when-the-sandbox-cannot-be-set-up)).

The next step needs `gitleaks`, which looks for secrets in what an agent returns, and `bwrap`, which closes the agent off
from most of your machine. [Install and upgrade](../install-and-upgrade/README.md) has the details.

## 2. Run the first task

```sh
qargi try
```

```text
qargi try: a first task with a prepared stand-in in place of an agent. No account, no network.
It takes a minute or two.
Made in ~/.cache/qargi-try/1, with its own data directory: nothing is written to your ~/.qargi.
In a project of yours, two steps of this set-up wait for your approval. Here qargi approves them itself, for this throwaway project only.

  the project     calc.py, test_calc.py                  one check: python3 -B test_calc.py
  the task        "Add a function sub(a, b) to calc.py."

attempt 1
  the stand-in works in its own copy of the repository   sandboxed, no network, cannot push
  it returns 1 patch and reports                         DONE, the check passes
  your repository after the run                          refs unchanged
  the form of what came back                             0 fail, 0 warn   (form only: nobody has run the check yet)
  the patch, on a branch of its own                      agent/sub-1   (nothing is merged)
  qargi runs the task's check itself, on that commit     FAIL  exit 1
        assert add(2, 3) == 5
        AssertionError
  merge into main                                        refused: main is unchanged
  The report said pass; the check says fail. A fail is final for this content: the way on is a new patch.

attempt 2
  the stand-in works in its own copy of the repository   sandboxed, no network, cannot push
  it returns 1 patch and reports                         DONE, the check passes
  your repository after the run                          refs unchanged
  the form of what came back                             0 fail, 0 warn
  the patch, on a branch of its own                      agent/sub-2
  qargi runs the task's check itself, on that commit     pass
  and once more on the exact tree of the merge, signed   pass
  merge into main                                        merged, because of that pass
  the signed record                                      ~/.cache/qargi-try/1/records/KEY/0001.pass.json

what you saw
  An agent's report is a claim. qargi ran the check itself, in a sandbox: no task is merged without that.
  The second attempt was checked again on the exact tree of the merge, and that result is signed.
  Every line above was a real qargi command:  qargi try --commands   (16 commands, with their full output in
  ~/.cache/qargi-try/1/log)

next
  check that record without qargi     qargi try --verify-lines   prints the three commands
  use qargi on your own repository    cd your-repository && qargi setup
  remove everything this made         qargi try --clean
```

Your directory may end in another number.

## 3. What happened, line by line

qargi made a small project with one program, `calc.py`, and one test. The task was to add a function. Each line below is a
line of the output, with the command behind it. `qargi try --commands` prints every command in full.

**The stand-in works in its own copy.** `qargi local prepare` makes a copy of the repository for the task, and
`qargi local run` starts the agent in it. The copy holds no sign-in, and its push address is disabled. That stops an ordinary
push. It is an obstacle, not a proof: an agent runs as your user. Here it also runs in a sandbox with no network.

**It returns a patch and reports.** A **patch** is a change written as a file. The agent hands back patches and a report
that says whether it is done. It does not change your repository.

**Your repository after the run: refs unchanged.** `qargi local verify` compares the branches and tags recorded before the
run with those after it. It leaves some refs out; [what it compares](../members-and-providers/verification-lifecycle.md)
says which.

**The form of what came back.** `qargi review check` looks at the patches and the report: their shape, the commit messages,
which files changed, and whether a secret slipped in. It does not run the task's test.

**The patch, on a branch of its own.** `qargi review apply` puts the patch on a new branch. Your main branch does not move.

**qargi runs the task's check itself, on that commit.** This is the last step of `qargi review apply`: it runs the test in a
sandbox without network, on the committed files of the branch. The branch stays when the test fails. [The task
check](../flow/task-check.md) says what is run and what it can see.

**Merge into main: refused.** In the first attempt `qargi review merge` finds the failure and merges nothing.

**Once more on the exact tree of the merge, signed.** A **tree** is git's id for one exact set of files. `qargi gate merge` is
a further step that a project can have. It builds the merge commit of the branch and `main`, runs the test on its tree, and
writes a signed record of the result. It moves `main` to the commit that it tested, and only when that commit passed.

## 4. Why the first attempt was stopped

The report was false. It said the test passed, and the test fails. The form of what came back was fine, so the form check
had nothing to say. Only running the test showed it.

A fail is final. qargi does not run the same check again on the same files, and no option turns the fail into a pass. The
way on is a change to the files, which makes a new tree.

## 5. What this did not show

- The stand-in is a script that applies prepared patches. It shows qargi's side of a task, not what an agent can do.
- The key that signed the record was made a minute earlier by the same command. The record shows how checking works, not
  that anyone you trust signed it.
- A pass says that the declared test passed. It says nothing about what the test does not look at.
- Two steps of the set-up need the owner's approval. `qargi try` gave both itself, for its own throwaway project only. On
  your repository the approval is yours.

## 6. Words you will meet from here on

| Word | Meaning | More |
|---|---|---|
| lead | the agent session you work in; it runs qargi for you | [overview](../README.md) |
| member | an agent that works on one task, in its own copy | [members](../members-and-providers/README.md) |
| runtime | the agent program that runs a member | [providers and runtimes](../members-and-providers/providers.md) |
| run | one attempt at one task, with its directory | [from run to merge](../members-and-providers/verification-lifecycle.md) |
| DONE | the task's own check: a command that says whether the task is finished | [from run to merge](../members-and-providers/verification-lifecycle.md) |
| gate | checks run on one exact tree | [the exact-tree gate](../flow/gate.md) |
| record | the signed note of what a gate saw | [check a record](check-a-record.md) |
| plan and approval | some commands first print what they would do, with a token; you approve that token in your own words | [help and conventions](../reference/README.md) |

## 7. Next

- [Your own repository](own-repository.md): set up qargi for your code with `qargi setup`.
- [Check a record without qargi](check-a-record.md). `qargi try --verify-lines` prints the three commands for the record
  you just made.
- `qargi help` shows the commands to start with, on one screen. `qargi help all` lists every command.
- `qargi try --clean` removes what `qargi try` made.
