"""The description of the qargi command line: the single source of the terminal help, the man page and
the bash completion. tests/test_help.py checks it against the scripts, so a flag or a verb that is added
without being described here fails the suite.

A verb is  verb(summary, args=[(NAME, type[, optional])], opts=[opt(...)], desc=..., examples=[...])
Argument and option value types drive completion: project (left out inside the project's repository; project:named is always given, as
the verbs that remove a project take it), instance, team, role, session, pack-skill,
pack-tool, member, file, dir, none, or a tuple of fixed words."""

import os
import sys

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import approvals as _APPROVALS  # noqa: E402  the class table of the verbs that ask the owner (lib/approvals.json), for the topic `approvals`

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "preferences.json"), encoding="utf-8") as _f:
    _PREFERENCES = __import__("json").load(_f)["keys"]                   # the keys of the owner's rules, for qargi help prefs

TAGLINE = "A gathering place for agent work: dispatch, review, remember."

INTRO = (
    "You describe one development task and the check that says when it is done. An agent works on it in its own copy of "
    "your repository and returns its changes as patches. You look at them, run your checks, and merge what passes. "
    "Such an agent is called a member when it runs on this computer; one in the cloud is used only when you ask for it. "
    "Members are instructed not to push. qargi keeps its settings and records in ~/.qargi, and inside your repository you "
    "can leave out the project's name. qargi help concepts explains the words, qargi help push says who may push, and "
    "qargi help dev how to run a checkout of qargi itself."
)

ROLES = ("build", "write", "review", "test", "lead")
ABILITIES = ROLES[:-1]   # the work roles; each is defined by roles/<role>/ROLE.md
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def _provider_models():
    """The model ids and aliases of the shipped runtimes (lib/provider.py, their catalogs followed), for completion."""
    import provider as P
    out = []
    for n in P.names(P.PROVIDERS):
        try:
            rows = list(P.models_of(n, root=P.PROVIDERS)["tiers"].values())
        except P.ProviderError:
            continue
        out += [r["model"] for r in rows] + [r.get("alias") for r in rows]
    return tuple(dict.fromkeys(m for m in out if isinstance(m, str)))


def __getattr__(name):
    """MODELS is read from the runtime descriptors the first time it is asked for (completion of a model value), not at import:
    every qargi command imports this table before it runs, and reading the descriptors is the costly part."""
    if name == "MODELS":
        globals()["MODELS"] = _provider_models()
        return globals()["MODELS"]
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


def opt(flag, help, arg=None, type="none"):
    return {"flag": flag, "arg": arg, "help": help, "type": type}


def verb(summary, args=(), opts=(), desc="", examples=()):
    return {"summary": summary, "args": [tuple(a) + (False,) if len(a) == 2 else tuple(a) for a in args],
            "opts": list(opts), "desc": desc, "examples": list(examples)}


HOOK_REC = ("Reads the hook's JSON on stdin and appends one small line to the run's event file under the state directory "
            "(ids, times, names and hashes; never command, message or error text). It always exits 0 at once, even on malformed input, "
            "so it cannot block an agent. Register it with qargi supervise hooks.")
ASKED = opt("--asked", "your request, in your words, naming the cloud instance for this operation", "REQUEST")
WORKTREE = opt("--worktree", "write the repo tier into DIR, another worktree of the project's repository (the same path inside it), instead of its checkout; the plan says on which branch to commit it", "DIR", "dir")
RUNTIME_GATE = opt("--runtime", "the extra local runtime to allow or stop for the project (models.extra_runtimes.local), in place of an extension", "NAME")
OPTION_GATE = opt("--option", "with --runtime: a run option of that runtime's definition (dispatch.run_config.options) to enable or stop for the project (models.run_options.local.RUNTIME), in place of the runtime itself", "OPTION")
ASKED_WORDS = opt("--asked", "your request, in your words (with --runtime)", "WORDS")
PLAN = opt("--plan", "the plan token printed by the same command without --approved", "TOKEN")
APPROVED = opt("--approved", "your go-ahead for exactly that plan, in your words", "WORDS")
# the two options of a verb whose token is enough (class go of lib/approvals.json, need_go_plan of lib/lib.sh)
GO_PLAN = opt("--plan", "the plan token printed by the same command without it; the token is enough to apply", "TOKEN")
GO_APPROVED = opt("--approved", "not needed; words given with --plan are written to the audit log", "WORDS")
GO_NOTE = "The token of the plan is enough to apply: no words are asked for. A changed plan has another token, and a member run is refused. "
DRY = opt("--dry-run", "print what the apply would do and change nothing: the plan with its token, then each refusal the apply would meet, ending with 'dry-run: N would refuse; nothing was changed'")
DRY_NOTE = ("--dry-run changes nothing: no ref, no push, no pull request, no audit line, no lock and no file in the state directory (QARGI_DRY=1 inside the verb: a helper that writes, "
            "or a git or gh command that is not a read, stops it with exit 70, a defect of the verb). It prints the plan with the same token the plain plan has, and ends with 'invalidated by: ...', "
            "the labels of the plan (what changing any of them makes the token stale). Given --plan TOKEN it also says what the apply would meet: the token is compared with the plan as it is now "
            "(plan-stale names the labels that moved), and each other refusal is printed in the normal format of a refusal, with dry=1 first in the detail of the contract line; the first refusal "
            "stops it, as it would the apply, except a check that is independent of the others, which is listed and the run goes on, so several may be shown. Origin is asked with git ls-remote "
            "and never fetched (the plan says 'not fetched'). The last line of standard output is 'dry-run: N would refuse; nothing was changed', and the exit status is what the apply would exit with: 0, "
            "or 1 when N is not 0. Ask it just before asking the owner: a token dies when what it hashed changes.")
EXEC = opt("--approve-exec", "name every executable the pack holds, separated by commas, to approve running them", "NAMES")
LOCAL_TARGET = opt("--target", "session.render_target of an eligible local runtime; omitted selects the project's member runtime", "TARGET")
TARGET = opt("--target", "claude-code renders for a local session; any eligible local session.render_target is supported; managed-agents (the default for apply) is the cloud update", "TARGET", ("claude-code", "managed-agents"))
PREFIX = opt("--prefix", "pick the notes under this path (repeat for several)", "PATH")
ROLE_SEL = opt("--role", "pick the notes under /roles/ROLE/", "ROLE", ROLES)
NOTE_KIND = opt("--note-kind", "pick the notes whose Kind: header is KIND (setup, gate, rule, ...)", "KIND")
POLICY = opt("--policy", "what to do when a note differs: conflicts (put the incoming one in /_conflicts/<date>/, default) or keep (leave it and report)", "POLICY", ("conflicts", "keep"))
KIND = opt("--kind", "which store: memory or reference (default: both)", "KIND", ("memory", "reference"))

REASONS = ("wrong-scope", "broke-check", "style", "too-slow", "too-costly", "skill-ignored", "skill-wrong", "brief-unclear", "gate-noise", "other")

# Options every verb takes, handled once by bin/qargi (lib/jsonplan.py), not by the verb. A verb that documents an option of the same name keeps it.
GLOBAL_OPTS = [opt("--json", "print the result as one JSON object with the verb, the plan, the token, the command that applies it and the exit status "
                             "(the output instead, when the verb gave no token: skill|tool import, seal and update give it in a structured result, "
                             "any other verb only as its last line, the token line in full, so a --dry-run, which ends with its own report, gives none); never supplies --plan or --approved")]

PROJECT_OPT = opt("--project", "the project, instead of the one inferred from here", "PROJECT", "project")
PERSON_OPT = opt("--person", "the person's rules, which hold in every project")
RULES_OPT = opt("--project", "the rules of one stored project", "NAME", "project")
MEMBER_PROJECT_OPT = opt("--project", "the project the member belongs to (default: the one in effect when it has the member, else the only project that has it)", "PROJECT", "project")
AS_OPT = opt("--as", "act as this lead identity (default: the identity in QARGI_LEAD, else the anonymous one: the instance id of this qargi state)", "ID")
FLOW_UNREACHABLE_OPT = opt("--assume-unreachable-ok", "go on although the shared marshal cannot be asked because its remote cannot be reached (without it that is a refusal, exit 3, nothing changed); recorded as marshal:unreachable-ok in the audit log")
FLOW_UNREACHABLE_NOTE = ("It asks the marshal first. With the shared refs backend a remote that cannot be reached is a refusal (exit 3, nothing changed; the message says what could not be reached and why) "
                         "unless --assume-unreachable-ok is given: then it goes on and the audit log gets a marshal:unreachable-ok line. A project whose marshal is local is not affected.")
UNREACHABLE_OPT = opt("--assume-unreachable-ok", "go on although the remote of the shared records cannot be reached (a claim stays provisional, a check answers from the cache); recorded as marshal:unreachable-ok in the audit log")
NOWRITE_OPT = opt("--no-write", "write nothing and fetch nothing: no record marked abandoned (a record whose branch is gone is still shown abandoned, as the writing call answers, but not stored), no audit line, no cache of the shared records updated, and no directory or file made, not even by the first load (it implies --no-fetch; the document of --json then says remote not-asked)")
RESOLVED_OPT = opt("--resolved", "use the merge you resolved and committed in the conflict worktree")
EXPECT_TREE_OPT = opt("--expect-tree", "the tree the merge must have, in full (40 or 64 hex digits; git rev-parse COMMIT^{tree}): a merge of another tree is refused, exit 1, and nothing moves; the plan token covers it", "TREE")
JOIN_MERGE_NOTE = ("BRANCH may be another feature (feature/A): NAME is then a join, which one whole-suite run, one finish and one approval cover for two reviewed features. "
                   "No other lead may hold the member (the marshal check, as for NAME itself: a member nobody leads passes, and its lease is released when the join lands it), and a join holds two features at most: a third, or a join whose own members would make more than two, "
                   "is refused (exit 1, code join-too-many) and nothing moves; NAME counts as one feature itself when it holds work of its own from before its first member merge (a task merge or a commit on its first-parent line since develop; a sync with develop is none), "
                   "so it then takes one member only, and a task merged after the first member is free (the fix of a failed run of the join). A member that is a join itself, and the work of another open feature that would reach the join other than as a member "
                   "(a task branch based on it, merged into a join), are refused (exit 1, code join-other-feature). The members are read from the history of the join: each merge on its first-parent line since develop "
                   "whose subject is the one this verb writes (Merge branch 'feature/A' into feature/NAME), its second parent the member's head as merged. "
                   "A conflict of a member resolved and committed by hand with another subject (--resolved) is given that subject, with the same tree, parents, author and committer "
                   "and its own message kept below, before the join moves, so the member is read; a note says so (a signature on that commit is lost: the commit is a new one).")
JOIN_FINISH_NOTE = ("For a join (feature merge NAME feature/A) the finish asks the marshal for each member as for NAME, after the graft file (finish-graft-file) so that no ancestry is read through a graft: "
                    "it refuses a member another lead holds (a member nobody leads passes), more than two features (exit 1, code join-too-many), "
                    "a member that is a join itself or the work of an open feature (one whose head is not inside develop) that is not a member, whatever merge brought it in (exit 1, code join-other-feature), "
                    "an open run of a member (exit 1, code feature-runs-open, the member named) and a member whose head is not inside the join because it moved after it was merged "
                    "(exit 1, code join-member-moved: merge it again, sync, verify, then finish), and its plan lists each member with its head, which the token covers, so the one approval "
                    "covers exactly those heads. Once develop holds the merge a member lands only when its current head is the one the plan named and develop holds it: its branch is deleted as finish deletes its own "
                    "(here, and on origin under branches.delete_merged local+remote when the plan named it), and its lease is released; a member that moved meanwhile (a finish cut off "
                    "and completed later), to a head develop holds or not, is kept with its lease and named, and so is one whose branch is not deleted because it is checked out outside the worktree root "
                    "or in a worktree with uncommitted changes. feature verify NAME makes the same checks of the members, the marshal apart, before its run (verify-not-finishable).")
EXPECT_TREE_NOTE = ("With --expect-tree TREE the merge, once built (a conflict resolved by hand with --resolved included), is compared with TREE before any ref moves: a merge whose tree "
                    "(read with git's replace objects off) is another is refused (exit 1, code merge-tree-unexpected) and the branches here and on origin stay where they were. "
                    "A pass counts only for the exact tree it ran on: give the tree the gates passed. Where the verb prints a plan, the plan shows the tree and its token covers it, "
                    "so another TREE is another token.")
REMOTE_NOTE = ("It asks the live origin with git ls-remote (QARGI_REMOTE_TIMEOUT seconds, default 10) where the branches are, not the last fetch, "
               "and says 'remote not checked' when origin cannot be reached.")
ON_NOTE = ("With --on DEST the suite runs on another host that has the same project and the same qargi: every call is ssh DEST qargi suite serve, the exact head goes there as a git bundle and nothing is pushed. "
           "Before a commit is sent the owner must have accepted the key of that host (qargi marshal signers add --suite), and its qargi, test command and verify.environment must equal those here; the lines of the project's doctor command are compared there before the suite starts. "
           "A pass comes back signed and counts only for exactly that commit and tree, and only when it left out no line that this host runs: what the suite reports as not run is held to the list of the last local pass that landed on develop (docs/reference/skip-report.md). "
           "Such a pass counts for feature finish and never for a release. The verb waits and asks again; Ctrl-C (exit 130) leaves the run there, and the same command shows it again and takes its result. "
           "A pass recorded for the head is enough while it counts; a fail refuses nothing, and the same command runs the commit again. --queue-wait then bounds the wait in the queue there, and --waive-environment does not go with it. "
           "Exit 0 only for a pass that counts, 1 for a fail, a refusal (remote-verify-..., remote-verdict-invalid) or a run that ended without a result, with nothing recorded for the last two; not in a member run (exit 2). docs/reference/suite-serve.md has the setup.")
SUITE_FAIL_NOTE = ("The output of the suite is kept in STATE/suite-logs/PROJECT.feature-NAME.log (PROJECT.release-VERSION.log for a release; the last run of each). When "
                   "the suite fails, the last lines of the output are the failing steps and tests that its report names, where the runner kept the logs of the failed steps, and the path of that log. "
                   "Any gate or test command may print the lines that are named, at the start of a line: a failing step is a line matching ^FAILED: (the step follows); a failing test is a line "
                   "matching ^FAIL( |:) or ^--- FAIL: (the name follows; the second is a Go test run's); the logs of the failed steps are a line ^logs of the failed steps: (the directory follows). "
                   "A command that prints none shows its last lines instead.")
QUEUE_WAIT_OPT = opt("--queue-wait", "wait at most SECONDS in the queue of the whole-suite runs (a whole number; without the option the wait has no bound; 0 refuses at once when the slot is not free): at the bound the run is refused as suite-queue-busy, exit 1, naming the holder, with nothing run, recorded or counted as an attempt", "SECONDS", "seconds")
QUEUE_NOTE = ("Whole-suite runs of one user never overlap on a host: before its suite starts the run waits in a queue, first in, first out (a run of qargi feature verify, qargi release verify or qargi suite run takes the one slot while its suite runs (and for the moment the verb reads its log) and not "
              "for the rest of the verb; qargi suite status lists them), and prints one line on standard error naming the holder (project, verb, name, how long), its own place and, when it is known, its expected start (local time), again only when the holder or the place changes. When it has the slot it prints its expected length: the median of the last three passes of the same command and verify.environment in the history, a guess (marked ~) from the last passes of the project when there are fewer, or unknown. These times are advice and decide nothing. The seconds it waited are not in the seconds of the suite; "
              "they are the queue_wait_s of its entry in the history. --queue-wait SECONDS bounds the wait. A run whose verb is killed while its suite still runs leaves the slot to that suite until it ends (two suites never overlap); a verb that waits and is killed leaves the line at once. A run started from inside the suite that holds the slot (its parent) stops at once with an error naming the holder instead of waiting for itself.")
WAIVE_ENV_OPT = opt("--waive-environment", "run once without these parts of verify.environment, which a refusal named (comma separated: signals, fds, tty, cpu; never env); needs --plan and --approved", "PARTS")
VERIFY_ENV_ANSWER = ("verify.environment (an object, or null for off) is the environment the whole-suite runs of feature verify and release verify start under: "
                     "fds (close or ci-like), ci_fds, cpu_quota (null, max or N%), env_pass (names taken from the caller) and env_set (names and values); an invalid declaration refuses with verify-env-invalid and the line that is wrong. "
                     "qargi keeps the declaration it last accepted in the state, apart from the answers. A first declaration, and a lower cpu_quota (from null, from max, or from a higher N%), apply at once; "
                     "every other change (removal, a higher quota, any change of fds, ci_fds, env_pass or env_set) loosens the environment and refuses with verify-env-change-unapproved and a plan token (the last line of its standard output, which --json reads): "
                     "the same command with --plan TOKEN --approved WORDS (the owner's words) applies it and writes the audit line project:verify-environment-loosened. "
                     "A member's guard refuses it, and a member run refuses it with exit 2: the token is printed to whoever asks, so the owner's words are the only approval.")
VERIFY_ENV_UNSET = ("Removing verify.environment (or verify) turns the environment off, which loosens it: it refuses with verify-env-change-unapproved and a plan token unless --plan TOKEN --approved WORDS is given "
                    "(the owner's words), and then writes the audit line project:verify-environment-loosened; the two options apply to verify and the keys below it, and to the owner answers, the push answers and the attribution rule below.")
OWNER_ANSWERS_NOTE = ("The owner answers say who the owner is to qargi and what the owner's keys sign: owner.principal (the literal principal of the owner's lines in the owner signers file, "
                      "whose place is fixed: /etc/qargi/owner_signers, else owner_signers in the qargi home; owner.signers is not an answer), owner.application and owner.grant_application "
                      "(ssh: and printable characters, at most 64 bytes: the application of the owner's release credential, touch and PIN, and of the grant credential, touch only; "
                      "never the same), owner.signing (request, the only value: no key signs on this host, so release sign-tag --key and release sign with release.sign.key are refused "
                      "with sign-on-host-off while --request and --signature FILE keep working; absent: a key may sign here too), release.tag_sign (true: the owner signs each release tag; it needs owner.principal and owner.application; false when absent), grants.enabled "
                      "(true: grants are honoured; it needs owner.principal and owner.grant_application; false when absent) and grants.epoch (a whole number, 0 when absent; a grant of "
                      "another epoch is dead, so raising it ends every grant of the project). Every set or unset that changes what one of them means, at the leaf or at the object that "
                      "holds it (owner, grants, release), also a first value and turning release.tag_sign off, is refused with a plan token (owner-answer-unapproved, exit 1, nothing "
                      "changed) unless --plan TOKEN --approved \"the owner's words\" are given, and in a member run (exit 2); one that changes nothing of what they mean (an absent "
                      "answer counts as its default, so release.tag_sign false where it is absent) is plain.")
REPO_PATH_NOTE = ("While the owner's rules of the project (qargi prefs) ask more than the built-in ones do, a change of repo.path takes a plan token and the owner's words (repo-path-unapproved, "
                  "exit 1, nothing changed): a session in the old repository would no longer read them. "
                  "So does a change that brings the project onto a repository that another stored project holds with other checks (check-answer-unapproved). Else it is plain.")
PUSH_ANSWERS_NOTE = ("The push answers say what is pushed to origin without the owner being asked each time: lead.push.local, lead.push.cloud, lead.push.branch_pattern, "
                     "lead.push.merge, lead.push.release, branches.push_features, branches.push_develop and branches.develop_deploys. One gets wider only with the owner's words: a set or unset that "
                     "widens one, at the leaf or as a whole lead, lead.push or branches object (judged key by key; an absent answer counts as its default), prints a plan of "
                     "all eight (PATH: OLD -> NEW (widened), (narrowed), with what the new value grants on the line below, or VALUE (unchanged)) and its token as the last line of standard output, and is refused "
                     "(push-answer-unapproved, exit 1, nothing changed) unless --plan TOKEN --approved \"the owner's words\" are given; the token covers exactly the eight rows "
                     "shown, so another value or a stored answer changed meanwhile needs a new plan. An applied widening prints 'push answers of NAME: widened with the "
                     "owner's words (...)' and writes a second audit line, project:push-grant, with the words and the push answers it stored (qargi lead status reads it, "
                     "as a record, never as an approval). A change that widens nothing (lead.push.local false, lead.push.cloud none, merge or release never, "
                     "branches.push_features towards never, branches.push_develop false, branches.develop_deploys true, a branch_pattern narrower than agent/*, credential_file or vault_id alone) is "
                     "plain and says what narrowed; unset of branches.push_develop while false is stored widens it, and so do branches.develop_deploys false and its unset while true is stored. A member run is refused any change of them, in "
                     "either direction (member-lead-verb, exit 2). A new project gets its first grant this way, after it is stored.")
TRAILER_FINISH_NOTE = ("With review.trailer_policy reject it reads the commits of the branch that no long-lived branch (repo.long_lived) nor, in a fork, the upstream line holds, and "
                       "refuses (exit 1, code finish-trailer-rejected) when a message has an attribution line: Co-Authored-By, a line that starts with Generated with or Generated by, or a "
                       "key of review.reject_trailers. The refusal names each commit, the line and how to reword it on the branch; a check that cannot be made refuses too (a "
                       "message with a NUL byte, say) and names what clears it. ")
TRAILER_MERGES_NOTE = ("The merges it makes or takes with --resolved are held to the same rule before any ref moves (a hook or a commit template can add such a line; for a merge kept from "
                       "an earlier run the file to remove is named). ")
TRAILER_PLAN_NOTE = ("A clean plan has the line 'attribution lines (review.trailer_policy reject): none in the N commit(s) of BRANCH that no long-lived branch holds'")
TRAILER_RESOLVED_NOTE = ("With review.trailer_policy reject a merge resolved by hand whose message has an attribution line is refused at --resolved (exit 1, code "
                         "finish-trailer-rejected); its worktree is kept: git commit --amend there, then run it again. ")
TRAILER_RULE_NOTE = ("The attribution rule is review.trailer_policy reject. Weakening it while it is on takes the owner's words, for set and unset alike: any other value or no "
                     "value for review.trailer_policy (only reject switches the rule on), a key out of review.reject_trailers that no key left covers, and a branch new in "
                     "repo.long_lived or upstream.into (a finish never reads the commits those branches hold), at the leaf or as a whole review, repo or upstream object. Such a "
                     "change prints a plan of the four answers (PATH: OLD -> NEW (weakened) or (changed), or VALUE (unchanged)) and its token as the last line of standard output, "
                     "and is refused (trailer-rule-unapproved, exit 1, nothing changed) unless --plan TOKEN --approved \"the owner's words\" are given; the token covers exactly the "
                     "four rows shown. An applied one prints 'attribution rule of NAME: weakened with the owner's words (...)' and writes a second audit line, "
                     "project:trailer-rule-weakened. Switching the rule on, adding a key and every change while the rule is off are plain; on a project of the plain methodology switching it on notes that only members' series are read there. To switch it off while "
                     "review.reject_trailers holds keys, set review as a whole without them: the refused set or unset of review.trailer_policy prints that command, one plan for both. A member run is refused any change of the two review answers and "
                     "any weakening (member-lead-verb, exit 2).")
TRAILER_FILE_NOTE = ("A file that weakens the stored attribution rule (see project set) is refused too (trailer-rule-unapproved, exit 1, nothing stored); with none stored, or a "
                     "stored rule that is off, there is nothing to weaken. A member run stores no file that changes review.trailer_policy or review.reject_trailers (exit 2).")
CHECK_ANSWERS_NOTE = ("The checks of a project are test_command, gates and release.test_command, what a whole-suite run of a feature or a release runs, and task_check.sandbox, the sandbox profile of the task check (qargi review done): what a pass means. "
                      "Every change of one, for set and unset alike, a first value and one inside a whole release object included, prints a plan of the four answers and its token as the last line of standard output "
                      "and is refused (check-answer-unapproved, exit 1, nothing changed) unless --plan TOKEN --approved \"the owner's words\" are given; the token covers exactly the rows shown. "
                      "An applied one writes a second audit line, project:checks-changed. The value that is stored already needs none, and an empty value counts as none; nor does task_check.sandbox with a profile built into qargi (terminal, default) that shows no more than the stored one. A member run is refused (exit 2).")
CHECK_FILE_NOTE = ("A project is not stored with other checks than the projects that hold the same repository already (check-answer-unapproved, exit 1, nothing stored): a worktree or a link is the same one, a separate clone of the same origin counts as another. "
                   "The checks (test_command, gates, release.test_command and task_check.sandbox; see project set) must be in the file as they are stored: a file that changes one is refused "
                   "(check-answer-unapproved, exit 1, nothing stored). With no answers stored for the project they are part of its set-up; a member run stores none (exit 2).")
PUSH_FILE_NOTE = ("The push answers (see project set) must be in the file as they are stored or narrower (none stored: their defaults): a file that widens one is "
                  "refused (push-answer-unapproved, exit 1, nothing stored), a narrower one is stored with the line note: the answers narrow the push answers of NAME (...), "
                  "and in a member run a file that changes one either way is refused (member-lead-verb, exit 2). A first grant is never in the file: widen it after "
                  "with qargi project set NAME PATH VALUE, which takes a plan token and the owner's words.")
ENV_NOTE = ("With the project answer verify.environment set, the suite, or each declared gate, starts through the launcher lib/suite_env.py, from a known state like a hosted runner's: "
            "default signal dispositions and an empty mask, only the descriptors the declaration allows, a session of its own with no terminal (the output goes to the log), "
            "a transient cgroup below qargi-verify.slice with the cpu controller on, and an environment built from an allowlist; each is read back. The verb makes the launcher's attempt before it makes the worktree. "
            "A part that cannot be applied refuses the run (exit 1, nothing run, nothing recorded) with a code (verify-env-signals, verify-env-fds, verify-env-tty, verify-env-cpu-no-systemd-run, verify-env-cpu-systemd-too-old, "
            "verify-env-cpu-no-user-manager, verify-env-cpu-readback), the part, what was found and a plan token; the same is printed for a part the launcher refuses during the run. "
            "A suite log or a directory for the reports that cannot be made is verify-env-no-log (exit 1, nothing run, no part and no token; under a waiver the log is made after the waiver is claimed, so the token is spent and the audit line is written). "
            "--waive-environment PARTS --plan TOKEN --approved WORDS runs the suite once without the parts a refusal named: only a refusal yields a token, which covers the project, the branch, its head, the declaration and exactly those parts, "
            "and is good for one run at that head (used again: verify-env-waive-used). A waived part is still attempted; when it fails it is recorded waived-failed with its code, the verdict line says so "
            "(full suite: pass at SHA (verify.environment: cpu waived-failed)) and status and finish show it again; the run is audited as verify:environment-waived. "
            "A setting that is off, a part that is off, env or another word is verify-env-waive-unknown; no token or words, or a token of other parts or another head, is verify-env-waive-unapproved. "
            "The words are the owner's: in a member run --waive-environment with --approved is refused (exit 2). A declaration in the answers that is not the one last accepted refuses with verify-env-change-unapproved. "
            "Without the answer nothing changes and there is nothing to waive.")
GATES_NOTE = ("Declared gates: the project answer gates is an ordered list of {name, command, tier} (command: a command line or a list of words, as test_command; tier: feature or release; names unique). "
              "Absent, test_command (release.test_command for a release) is run, as before. Declared, the gates run instead and test_command is not also run (a gate whose command is the same runs it): "
              "feature verify runs the gates of tier feature in order and release verify the feature tier, then the release tier, each stopping at the first failure (the rest are listed as not run). "
              "The verdict line is still 'full suite: pass|fail at SHA', and the run record and the status lines list each gate with its result. "
              "A gate may also list ci_jobs, the CI jobs (names or ids) that run its check under another name: the CI scan of release verify reports them as covered by the gate. "
              "A feature gate may name a release gate in covered_by when that gate's command runs the same check: release verify then lists the gate as covered by it and does not run it "
              "(its result is 'covered by NAME' when NAME passed, 'not run' when NAME failed or was not reached); feature verify still runs it. The name must be a release gate. "
              "Declare the gates cheapest first: a run stops at the first failed gate, so a cheap gate that fails first spares the cost of the slower ones after it. "
              "When a failed gate ran after a gate of its tier that took at least 2 s more and at least twice as long (the seconds are whole seconds), the failure report says so in one line (advice: gate NAME (Ns) failed after gate SLOWER (Ms) of tier TIER, "
              "which took longer: declare the gates cheapest first, since a run stops at the first failed gate); it changes no verdict and refuses nothing. "
              "The order is part of the identity of the gates (the command a record keeps), so a new order makes the earlier runs stale: a verify of the old order no longer counts, and the suite runs again.")
OTHER_RUNS_NOTE = ("Before it starts it warns on standard error, and goes on, when another suite may be running: a whole-suite run of the project in progress, a local run "
                   "of the repository with a file changed in the last QARGI_ACTIVE_MINUTES minutes (default 10), or a tests/run.sh process in the repository (Linux); a run of this user that holds or waits in the queue of the whole-suite runs is named by the queue (below), not warned about.")
RELEASE_TAG_LINE_NOTE = ("The tag line says whether the tag is or will be signed by the owner (release.tag_sign), and whether an owner key is in use on this host; it is shown, "
                         "and changes no refusal. ")
FINISH_AUTO_NOTE = ("--plan TOKEN with no --approved applies the plan without the owner's words when all of these hold; the plan prints each with its state and says whether words are needed, and the apply reads them "
                    "again once the token fits and once more right before anything moves: review, the head has a sign-off (qargi feature review), its own or, for a clean join, one of each member; suite, the history holds a pass of the head made on this host and at most "
                    "one run of it that did not pass, a cut-off one included; skips, that pass left out no line that develop's last pass on this host ran (with no such list yet: none, or the suite never reported any); tasks, the lead replaced the check of no task in it (qargi review done --why); paths, the feature changes no submodule, no path of the owner's ask_paths and, in qargi's own repository, no file that decides what is asked; rule, finish is auto and autonomy "
                    "is act for the person and every stored project of the repository (qargi help prefs); seat, no managed seat leads the project; checks, no other stored project of the repository has another test_command, gates or "
                    "release.test_command; deploy, the answer branches.develop_deploys is false; origin, origin's develop, asked live, is the develop the feature is merged into, so the push sends the feature and the merge and nothing else, and a push goes to the repository of the answer repo.url; data and tool, the installed qargi judges with its own configuration and state. CI definitions are not asked about: the sign-off names and accepts each. "
                    "With no sign-off it is refused as finish-needs-review: get the review, which is no question to the owner. Anything else that fails refuses it as finish-needs-words (both exit 1, nothing moved), with each reason named. "
                    "The owner's words for the finish do not replace the review either: with --approved a head without a sign-off is refused the same way, unless --without-review is given in the plan and the apply. Its plan asks for a finish without a review, its token covers what was missing, so a review that arrives later voids it, and the audit line names it. Use it only when the owner said exactly that. "
                    "When the conditions cannot be read at all, no sign-off is known, also on a head that has one: a finish with the owner's words is refused the same way and goes only with --without-review. "
                    "The gates below refuse with words too. With --approved none of the other conditions stops the finish, and the audit line names those that were not met. The audit lines (feature:finish-begin before anything moves, feature:finish after) hold the words, or 'by qargi's rule' without any, the merge, the head, the tree, develop before, the suite run and the review. A finish begun with words and completed without them says so and counts as one with words. "
                    "A finish that was cut off before origin's develop (or, with nothing to push, develop here) held its merge is a new finish, with every gate and condition. After that it is only completed: without words when that first line shows it was begun so, or when only origin holds the merge yet and every condition holds; else with words, and one begun with --without-review takes the option again too. A member's run is refused, with words too (member-lead-verb). "
                    "Nobody watches CI after the push yet: look at the runs on develop yourself. The conditions and their limits: docs/flow/git-flow.md, Without your words. ")
RELEASE_TAG_OWNER_NOTE = "With release.tag_sign the tag is taken by its object id: refs/tags/VERSION, read with replace objects off, must be an annotated tag that verifies by its id now as the owner's signed tag of VERSION on its commit (against the owner signers file as it is now) and be the object the owner receipt records when there is one (tag-foreign otherwise); while an owner-signed finish of VERSION is prepared, signed and not pushed, or past an attempted push, the tag is refused. "
TAG_NOTE = ("When the tag VERSION exists it also warns about a tag that has no GitHub release (asked with a read-only gh release view, through QARGI_GH, default gh; "
            "a gh that is missing or not logged in is a note) and about a tagged commit that lacks .github/workflows/release.yml while the branch has it, because "
            "a pushed tag starts that workflow only when its own commit contains it. Warnings and notes never fail the verb.")
HOTFIX_OPT = opt("--hotfix", "a hotfix: branch from master, finish into master and the open release branch (or develop)")

GROUPS = [
    ("Start here", ["try", "setup"]),
    ("Set up", ["project", "methodology", "cloud", "agent", "role", "provider", "provision", "env", "doctor", "paths", "instances", "skill", "tool", "packs", "medium", "generator", "discover", "capability"]),
    ("Run a task", ["feature", "marshal", "release", "branch", "changelog", "upstream", "backlog", "flow", "history", "suite", "gate", "campaign", "ref", "push-request", "start", "send", "status", "report", "noticed", "plan", "watch", "collect", "stop", "close", "mark", "track", "local", "render", "supervise"]),
    ("Review and apply", ["review", "secret-scan", "team", "artifact"]),
    ("Memory", ["memory", "canon"]),
    ("Lead and credentials", ["lead", "prefs", "credential", "owner", "hook"]),
    ("Export and import", ["export", "import"]),
    ("Other", ["upgrade", "help", "version"]),
]

FIRST_SCREEN_TITLE = "qargi: hand a task to a coding agent, and check the result before you merge it."

CORE = [   # the first screen, at most ten commands; every other command is an extra (COMMANDS[name]["area"], set at the end of this file)
    ("Try it", [("try", "Watch a first task from start to end: no account, no network")]),
    ("Set it up", [("setup", "Set up your own repository: you see a plan and approve it"),
                   ("project", "Show or change the settings of your repository"),
                   ("agent", "Name the agents that work for you, and list them")]),
    ("Hand out work", [("local", "Give an agent a task, in its own copy of your repository")]),
    ("Check the result and take it in", [("review", "Check what the agent returned, then put it on its own branch"),
                                         ("gate", "Run your checks, merge only what passes, keep a signed record"),
                                         ("feature", "With a develop branch: collect tasks, test once, merge once")]),
    ("Release", [("release", "With a develop branch: make a release or an urgent fix")]),
    ("More", [("help", "Explain a command, for example: qargi help local")]),
]

COMMANDS = {
    "try": {
        "summary": "See a first task from start to end, with a prepared stand-in for the agent: no account, no network",
        "desc": ("It makes a throwaway directory, ~/.cache/qargi-try/N (below XDG_CACHE_HOME when that is set), with a small repository, a signing key and a data directory of its own, and runs the "
                 "verbs of a task there. The stand-in answers with prepared patches. The first one breaks a function and reports success all the same: qargi review apply runs the task's check itself, "
                 "which fails, and the merge is refused. The second one passes, and its merge is let in by the signed record of the exact tree. It takes well under a minute. "
                 "Nothing is written to your ~/.qargi, and QARGI_HOME, QARGI_CONF, QARGI_STATE and the other variables of qargi are not handed on, but for QARGI_BWRAP, which names the program of the sandbox and no data. "
                 "Two of the verbs take the owner's words; qargi gives them itself (qargi try: throwaway project), for the project in the directory it has just made and for no other. "
                 "The stand-in is a runtime in such a directory only: elsewhere qargi does not know its name. "
                 "First it checks this machine as qargi doctor does (git, gitleaks, the tools, bubblewrap and the sandboxes). When something is missing it prints that row with its fix and exits 1, "
                 "with nothing made: there is no mode without the sandbox or the secret scan. "
                 "Exit 0 only when the first patch was stopped and the second one merged; anything else prints the command that went another way, its output and the place of the logs, and exits 1. "
                 "Refused in a member run (member-lead-verb, exit 2)."),
        "scripts": ["first_task.py"],
        "usage": [],
        "global_opts": False,
        "opts": [opt("--commands", "print the commands the newest first task ran, in their order; the output of each is in the directory log/ beside them"),
                 opt("--verify-lines", "print the three commands that check the signed record of the newest first task with ssh-keygen and a program that shares no code with qargi"),
                 opt("--clean", "remove every directory qargi try made and recorded, and nothing else: one that was replaced, one whose qargi try still runs and what it did not make are left alone, and named")],
        "examples": ["qargi try", "qargi try --commands", "qargi try --verify-lines", "qargi try --clean"],
    },
    "setup": {
        "summary": "Set qargi up for your own repository: one plan, one approval",
        "desc": ("Run it in the repository, or give its directory. It reads the repository and the programs on PATH, prints what it found with the option that changes each line, and changes nothing. "
                 "The plan names every command that the one approval stands for: qargi project attach (the answers, stored outside the repository) and, for a runtime that keeps member files, "
                 "qargi agent add worker and reviewer, whose files in the checkout are hidden from git through .git/info/exclude; for a project stored before without a runtime for its members, qargi project set. "
                 "It gives no approval itself: --plan with the printed token and --approved with your words run those commands, and the words are recorded with each that takes them. "
                 "The token covers the commit read, the answers, the agent program (its path and content) and the commands: when one of them changes the token is refused (plan-stale). "
                 "It asks no question at the terminal. What it cannot decide (two agent programs, a name that another project has, a repository without a commit) is listed under needed with the option to add, "
                 "there is no token, and the exit status is 1. A missing test command or a missing agent program does not hold the plan back. "
                 "The flow is gitflow when there is a develop branch, else plain. Only a program whose definition gives a version command is asked for its version. "
                 "When a command fails after an earlier one stored something, it says what is stored and what is left, and exits 1; run it again and the plan holds only what is left. "
                 "It changes no answer that is stored: with everything there it says so and prints the first task. Refused in a member run (member-lead-verb, exit 2)."),
        "scripts": ["setup_project.py"],
        "usage": [("[DIR]", "dir", True)],
        "global_opts": False,
        "opts": [opt("--name", "the project name (default: from the remote or the directory)", "NAME"),
                 opt("--url", "the repository URL, when origin is missing or not the one to store", "URL"),
                 opt("--flow", "plain (tasks start from the main branch) or gitflow", "plain|gitflow"),
                 opt("--test", "the command that runs the whole test suite, when none or a wrong one was recognised", "COMMAND"),
                 opt("--agent", "the runtime of the members, one that qargi ships and whose program is on PATH", "NAME"), PLAN, APPROVED],
        "examples": ["qargi setup", "qargi setup --agent codex --test 'make check'", "qargi setup --plan TOKEN --approved \"store it\""],
    },
    "project": {
        "summary": "Store the answers about a project, once, outside the repository",
        "desc": ("The answers are the repository, its long-lived branches, the roles that exist (build, write, review, test) "
                 "with each role's base branch, model, effort, packages and skills, the memory stores, the budget, and "
                 "optionally a lead with teams and a push grant. Provisioning and dispatch read them. Push policy per role "
                 "is none for members: they are instructed to return patches without pushing. The lead's grant is separate (qargi help push)."),
        "scripts": ["project.sh"],
        "verbs": {
            "template": verb("Print an answers file with defaults", [("NAME", "none")], [opt("--methodology", "the methodology the answers follow (default gitflow, which adds no methodology answer)", "NAME", "methodology")],
                             desc="Edit it, then store it with init. models.provider is empty and must be set (the provider the project's agents run on; there is no default); project validate reports it while it is not. No role names a model: it takes the provider's tier once one is set. With --methodology the answers carry its name, its long-lived branches (plain: main only, not master and develop) and the bases of its roles; a methodology that does not pass qargi methodology check is refused. project validate refuses a methodology answer that does not pass it either.",
                             examples=["qargi project template notes --methodology plain > notes.json"]),
            "init": verb("Validate and store an answers file", [("NAME", "none")],
                         [opt("--answers", "the answers file to store", "FILE", "file"), opt("--force", "replace stored answers")],
                         desc=("A project stored for the first time gets an id, 32 lower-case hex characters that qargi makes and keeps in the answers as id (qargi project id NAME prints it). "
                               "A file that carries an id is refused (project-id-change, exit 1, nothing stored) when no id is stored for the project: only qargi makes one, so answers printed by project show cannot start a second project with the id of the first. "
                               "With --force the stored id stays: a file without id takes it, a file with another is refused (project-id-change); answers stored without an id stay without until qargi project id NAME makes it. "
                               "render.owner and render.broker (the key the render envelopes are signed by, and the broker's key and the command the lead's render gate runs) must be in the file as they are stored (out of it when none is stored): "
                               "a file that changes either is refused (render-answer-unapproved, exit 1, nothing stored); change them with qargi project set NAME render.owner|render.broker VALUE, which takes a plan token and the owner's words. "
                               "The owner answers (owner.*, release.tag_sign, grants.*; see project set) must mean in the file what they mean as stored (an absent answer counts as its default; none stored: "
                               "every one at its default): a file that changes one is refused (owner-answer-unapproved, exit 1, nothing stored); change them with qargi project set|unset, which takes a plan token and the owner's words. "
                               "With --force, repo.path stays as stored while the owner's rules of the project (qargi prefs) ask more (repo-path-unapproved, exit 1, nothing stored); change it with qargi project set. "
                               + PUSH_FILE_NOTE + " " + TRAILER_FILE_NOTE + " " + CHECK_FILE_NOTE + " While branches.develop_deploys has no value it prints the set-up question about it and the command of each answer. The stored answers are read and written back under a lock (a file .NAME.lock beside them)."),
                         examples=["qargi project template acme > acme.json", "qargi project init acme --answers acme.json"]),
            "new": verb("Start a new project: its directory, a git repository on the methodology's branches and generic files", [("NAME", "none")],
                        [opt("--methodology", "the methodology (default gitflow; plain for a project whose output is documents)", "NAME", "methodology"), opt("--dir", "where to create it (default ./NAME; must be absent or empty)", "DIR", "dir"),
                         opt("--param", "a methodology parameter as name=value (repeat), for example test_command; gates=JSON declares gates, which are stored in the answers too when --url is given", "NAME=VALUE"),
                         opt("--url", "the repository URL; with it the qargi answers are stored too", "URL"),
                         opt("--deployment", "a deployment option to record and explain (see qargi methodology deployment)", "ID"),
                         opt("--develop-deploys", "the set-up answer branches.develop_deploys, with --url: does a push to the develop branch deploy or publish something? yes: every feature finish asks for the owner's words; no: a finish whose conditions hold runs by itself", "yes|no", ("yes", "no")),
                         opt("--provider", "the provider the project's agents run on (models.provider, with its models); not stored when omitted (qargi provider list)", "NAME"),
                         opt("--provider-local", "the runtime of the local surface (models.provider.local); use it with --provider-cloud instead of --provider", "NAME"),
                         opt("--provider-cloud", "the runtime of the cloud surface (models.provider.cloud)", "NAME"), PLAN, APPROVED],
                        desc=("Prints the plan (directory, branches, files, deployment options with instructions) and a token; with --plan and --approved it creates the "
                              "directory, runs git init, writes the generic files in a first commit and creates the long-lived branches. With --url (the answers are stored) a --provider or --provider-local runtime that does not confine reads (a command runtime whose definition has no dispatch.reads that confines them) adds the warning line members on NAME can read ... reads are not confined to the plan; it asks for no phrase. Nothing is pushed and no remote "
                              "is created: say where it goes with git. The files mention no tool of yours. They include an AGENTS.md with a Development environment section and a Makefile "
                              "with stub bootstrap and doctor targets (the doctor fails until you fill it in); see qargi help environment. With --methodology plain the repository has the one branch main and holds README.md, CONTRIBUTING.md, AGENTS.md, artifacts/ and BACKLOG.md: no develop, no VERSION, no changelog, no CI and no Makefile (the answers stored with --url name BACKLOG.md as the backlog file). --json prints the plan and its token as one object; the token approves the same plan. "
                              "The answers stored with --url hold no push answer wider than the defaults (see project init) but the one that --develop-deploys no gives, which the plan shows and its token covers: any other first grant is a qargi project set with the owner's words, after they are stored. "
                              "Without --develop-deploys the plan and the end print the question, once: a feature finish asks for the owner's words until it is answered."),
                        examples=["qargi project new acme --param test_command='make test'", "qargi project new acme --dir ~/src/acme --url https://github.com/me/acme", "qargi project new notes --methodology plain --url https://github.com/me/notes"]),
            "attach": verb("Attach to an existing repository: read it, show the answers and the gaps, store on approval", [("[DIR]", "dir")],
                           [opt("--name", "the project name (default: from the remote or the directory)", "NAME"),
                            opt("--methodology", "the methodology to compare with (default gitflow)", "NAME", "methodology"),
                            opt("--url", "the repository URL, when it has no origin remote. Without one the project is of this machine only: no cloud runtime can be set, and the cloud verbs and release publish refuse it (project-no-url). An address that holds a sign-in, here or as origin, is refused and not shown (repo-url-sign-in)", "URL"),
                            opt("--test", "the command that runs the whole test suite (test_command), instead of the one recognised", "COMMAND"),
                            opt("--provider", "the provider the project's agents run on (models.provider, with its models); not stored when omitted (qargi provider list)", "NAME"),
                         opt("--provider-local", "the runtime of the local surface (models.provider.local); use it with --provider-cloud instead of --provider", "NAME"),
                         opt("--provider-cloud", "the runtime of the cloud surface (models.provider.cloud)", "NAME"),
                            PLAN, APPROVED, opt("--force", "replace the detected answers, keep the rest"),
                            opt("--data", "print the token and the answers of the plan as one JSON object and no text, as qargi setup reads them")],
                           desc=("Reads the repository (branches, tags, version and changelog files, test command, CI) and changes nothing in it. Prints the answers it "
                                 "would store, the gaps against the methodology and what it could not determine, and a plan token. With --plan and --approved it "
                                 "stores the answers outside the repository. The safe gaps are closed by qargi project adopt, the rest by hand. It reads the tree of the "
                                 "methodology's integration branch (develop), else of the default branch, else of HEAD, and says which; never the working tree. It prints "
                                 "origin as read and the https url it normalises to. When the stored answers declare gates it lists them after the test command line (tier, name, command, "
                                 "the feature tier first) and says they replace the detected test command. If answers are already stored it shows stored against detected, lists the fields "
                                 "the stored file lacks, stays read-only and gives no plan token; with --force the plan replaces what it detects and keeps what it "
                                 "cannot (the roles' models and effort, cloud, memory, budget). It reports what it found of the development environment (section, task runner, "
                                 "bootstrap and doctor commands; a command the stored answers declare in env.* is in effect) and lists the pieces that are missing as gaps. A declared setting or a "
                                 "versioned unreleased heading right after a release is printed apart, as noted, not a gap. The lead's accepted deviations (the answer methodology_accepted, a list of "
                                 "{gap, reason, date}, the gap written as it is printed here: file: CONTRIBUTING.md) are printed apart from the open gaps, and one whose gap is gone says "
                                 "'accepted, no longer applies'. It never guesses a provider: models.provider (and the roles' models) are stored only with "
                                 "--provider NAME, and without it the output says so; with --force --provider fills in a provider that is not set and never replaces one. "
                                 "A runtime that does not confine reads, named with --provider or --provider-local, adds the line warning: members on NAME can read the real ~/.codex ... reads are not confined; it asks for no phrase. "
                                 "The push answers it would store are checked as for project init: as stored or narrower, and with --force the stored grant is kept, which passes. So is the attribution rule: --force takes the long-lived branches it "
                                 "detects, and is refused when one is new to a rule that is on (trailer-rule-unapproved). "
                                 "When --force would change the stored test command, the plan shows the old and the new one and its token covers both.")),
            "adopt": verb("Adopt an attached repository: create the missing long-lived branches and the missing methodology files on a branch to review", [("NAME", "project")],
                          [opt("--methodology", "the methodology (default: the project's, else gitflow)", "NAME", "methodology"),
                           opt("--show", "also print everything the plan token covers: the refs it starts from, the branches, and the full content of each file to write (changes nothing; not with --plan)"), PLAN, APPROVED],
                          desc=("Prints the plan and a token: the local branches it would create (at the default branch tip; main stands for master; none is moved) and the files from the "
                                "methodology that do not exist, written as one commit on agent/adopt-NAME cut from develop. With --plan and --approved it creates exactly that. Existing "
                                "branches and files are never changed, nothing is pushed or checked out, and a second run finds nothing to do. Changelog format, tag format and CI content "
                                "are listed as left for you, and so are the bootstrap and doctor targets a repository with a task runner lacks (an existing file is not edited), and long-lived branches "
                                "that share no history (a master made as a snapshot has no merge base with develop): none is joined here, and the line says that release push joins the history of master. "
                                "The AGENTS.md section it drafts names the repository's own runner and only the bootstrap, dry-run and doctor commands the repository has or declares (env.* in the answers); a line for a command it lacks is left out. "
                                "The changelog sentence of the runtime's instruction file and CONTRIBUTING.md is rendered from the project's release.changelog.unreleased heading and release.changelog.numbered. A declared setting (release.version_file none) "
                                "and a versioned unreleased heading right after a release (no unreleased section yet; the last release is X) are printed apart as noted, not gaps. A repository that has AGENTS.md or the runtime's own instruction file "
                                "gets a list of what adopt does about each (it edits neither): with an instruction file of the runtime and no AGENTS.md it writes AGENTS.md with the Development environment section only, and says to add the @AGENTS.md import line to that file. "
                                "An accepted deviation (methodology_accepted: a gap named file: X or branch: X) is left out of the files and branches it would write, and printed apart from what is left for you; one whose gap is gone says 'accepted, no longer applies'. "
                                "Refused (exit 2) with a dirty working tree, a detached HEAD, no commits, a project that is not attached, and in a member run."),
                          examples=["qargi project adopt acme", 'qargi project adopt acme --plan TOKEN --approved "go ahead"']),
            "id": verb("Print the project's id, making it once for a project stored without one", [("NAME", "project")],
                       desc=("The id is 32 lower-case hex characters that qargi makes once, when it first stores the project (init, new, attach), and keeps in the answers as id; it never changes while the project is stored, "
                             "and it is not a credential. A project stored before the id existed has none: this verb makes one, stores it (an audit line, project:id) and prints it, and every later call prints the same one, "
                             "also two at once (the answers are read again under a lock). It is the only verb that makes an id for stored answers: project set and unset refuse the path id, a file given to init or an archive imported with another id is refused (project-id-change, exit 1, nothing stored), "
                             "and an imported id that another stored project holds is refused (project-id-taken, exit 1). "
                             "The id is not shared through the marshal remote: two machines that set a project up separately have two ids and can never import each other's answers; "
                             "only export and import carry one. At an upgrade, make the id on one machine and import the answers on the others before they run this verb; "
                             "if two machines made ids separately, remove the project on one (qargi project remove) and import from the other. "
                             "Refused in a member run (exit 2): the answers are the lead's. A name with no stored answers is refused (project-remove-unknown, exit 2, nothing changed), the same refusal as project set, unset and remove give."),
                       examples=["qargi project id acme"]),
            "set": verb("Change one answer", [("NAME", "project"), ("PATH", "key"), ("VALUE", "value")], [PLAN, APPROVED],
                        desc=("PATH is dotted (budget_cents, roles.write.effort, lead.push), with no empty segment (a..b and a. are refused, naming the path); VALUE is JSON or a plain string. packs.member_skills uses qargi packs member-skills PROJECT --enable|--disable and refuses direct set/unset or whole packs-object replacement. models.extensions, models.extra_runtimes, models.run_options, models.accept_no_barrier, models.accept_no_sandbox, models.reads_ack and models.runtime_exec are refused here: they change only through qargi provider enable|disable (an extension, a runtime with --runtime, or an option of a runtime with --runtime NAME --option OPT) and qargi provider accept (--no-barrier, --surface local --no-sandbox for models.accept_no_sandbox, --reads for models.reads_ack, the owner's acknowledgement of read exposure, or --surface local --executable PATH and --clear for models.runtime_exec, the program the owner pinned for a runtime). "
                              "models.instruction_budget.RUNTIME (a whole number of bytes from 1 to 262144) is a plain set: how many bytes of the checkout's instruction file a member of the runtime reads (dispatch.instruction_budget of its definition: codex reads AGENTS.md only up to project_doc_max_bytes, 32768 bytes by default, and never sees the rest of a longer file); a run of that runtime writes it into its configuration file, and a project with no such answer gets the runtime's own budget. project validate refuses a value that is not in the bound and a runtime the project has not enabled. "
                              "profiles.NAME.options (a list of the options of the profile's runtime that the project enabled with qargi provider enable PROJECT --runtime NAME --option OPT) is a plain set that only selects among them; project validate refuses one that is not enabled and one on a profile of the reviewer base. "
                              "profiles.NAME.runtime (the runtime a profile's members run on: the project's own, or one enabled with qargi provider enable PROJECT --runtime NAME) is a plain set, with a hyphen allowed in the profile's name (profiles.codex-build.runtime), and a member's guard refuses it as it does roles.NAME.tools. "
                              "Setting models.provider.local (or models.provider) to a runtime that does not confine reads prints a warning line: members on NAME can read the real ~/.codex ... reads are not confined, and the command that acknowledges it (qargi provider accept NAME --surface local --reads); it asks for no phrase. "
                              "methodology_accepted (a list of {gap, reason, date}: the deviations from the methodology the lead accepts) is the lead's: a member run is refused. "
                              "roles.ROLE.tools is the list of the tools a role needs beyond its apt packages, each {kind, name, ...}: kind go (name a package path, version a tag: go install NAME@VERSION), "
                              "kind binary (name the file name, version, url of the file itself, sha256 of it: downloaded to ~/.local/bin and kept only when the hash matches) and kind submodule "
                              "(name as in .gitmodules, path: checked out in each member clone by qargi local prepare). env plan lists them, env apply installs them and env check reports one that is "
                              "missing or wrong; a member's guard refuses setting them (and a whole role), as it refuses release.*, test_command, gates, env.*, upstream.*, site.*, backlog.*, ci.*, methodology_accepted, verify.environment, render.*, push_request.*, task_check.*, git.* and review.*. task_check.sandbox is the id of the sandbox profile the task checks run in (a file ID.json of check-record/profiles, default the built-in terminal, never none; docs/flow/task-check.md). push_request ({mailbox, project, role, branch, next, result, owner_first}) says where the push requests of a lead that cannot write to origin and their answers go (qargi push-request; docs/flow/push-requests.md). render.owner ({principal, fingerprint}: the owner's pinned SSH key, which every render envelope is signed by) and render.broker ({key, command, timeout_seconds}: the broker's ssh-ed25519 public key line, the argv of the command that reaches it and its timeout, 1 to 3600 seconds, 120 when absent) are what the lead's render gate trusts and runs; project validate checks their form, and a set that changes either (render, render.owner, render.broker or a key below them) "
                              "is refused with a plan token (render-answer-unapproved, exit 1, nothing changed) unless --plan TOKEN --approved \"the owner's words\" are given, and in a member run (exit 2). "
                              "backlog.file is the markdown file of the project's backlog (qargi backlog); a path outside the repository is fine. "
                              "git.author ('Name <email>') is the author qargi review apply gives the commits it applies, and review.keep_author true keeps the member's author instead; "
                              "review.scrub (a command line or a list of words) is run by qargi review check (and by qargi review apply, unless a passing check recorded the same series) on the applied series with the range in QARGI_SCRUB_BASE and QARGI_SCRUB_TIP, and review.trailer_policy reject fails a commit with a "
                              "Co-Authored-By or Generated-with trailer (none is the default); review.reject_trailers is a list of further trailer keys (letters, digits and hyphens, * for any run of them, for example "
                              "[\"Signed-off-by\", \"X-*\"]) refused under the policy reject (setting it while the policy is not reject is refused), and the failing verdict names the commit, the line of its "
                              "message and the entry that matched; a member's guard refuses setting them. "
                              "runs.owned_refs is a list of glob patterns for the refs a runtime or harness creates in the repository, which local verify and clean accept and name (see local verify); "
                              "the guard refuses it to a member too. Setting it also records an approved copy in the state (approved/owned-refs.json), which lets a plain qargi local clean of a finished run use the answer "
                              "of today (see local clean); project unset, init, new, attach and remove take the copy away, and so do qargi import and lead state import when they change the answer. An edit of the answers file makes no copy and removes none: "
                              "it suspends the approval until the file says again what you approved, so withdraw an approval with project unset or project set. "
                              "It prints the new value and then 'was: OLD' (the JSON the answer held, or '(not set)' when the key was absent) and writes an audit line (project:set, with the old value). "
                              "A null stored for an optional answer (git.author, gates, review.*, backlog.*) is the same as not set, and project validate accepts it; qargi project unset removes the key itself. "
                              "The path id is refused (project-id-change, exit 1, nothing changed): the project's id is made once by qargi (qargi project id NAME) and no verb changes it. "
                              "The stored answers are read and written back under a lock (a file .NAME.lock beside them), so a set and a project id made at the same moment both stand. "
                              "A name with no stored answers is refused (project-remove-unknown, exit 2, nothing changed), also when the answers are removed while the set waits for the lock. "
                              + VERIFY_ENV_ANSWER + " " + OWNER_ANSWERS_NOTE + " " + PUSH_ANSWERS_NOTE + " " + TRAILER_RULE_NOTE + " " + CHECK_ANSWERS_NOTE + " " + REPO_PATH_NOTE + " --plan and --approved apply to this answer (verify, verify.environment or a key below it), to the owner answers (owner, grants, release or a key below them), to the push answers (lead, lead.push or a key below it, branches, branches.push_features, branches.push_develop and branches.develop_deploys), to the answers of the attribution rule (review, review.trailer_policy, review.reject_trailers, repo, repo.long_lived, and upstream or a key below it), to the checks (test_command, gates, release.test_command, or release as a whole), to repo.path and to render.owner and render.broker only; any other path refuses them (exit 2)."),
                        examples=["qargi project set acme roles.write.effort high", "qargi project set acme packs.none true", "qargi project set acme git.author 'Example Author <author@example.com>'",
                                  "qargi project set acme roles.test.tools '[{\"kind\":\"go\",\"name\":\"acme.test/ci\",\"version\":\"v1.2.0\"}]'"]),
            "unset": verb("Remove one answer", [("NAME", "project"), ("PATH", "key")], [PLAN, APPROVED],
                          desc=("PATH is dotted, as for set. Prints 'was: OLD' (the JSON the answer held) and writes an audit line (project:unset, with the old value). It refuses what set refuses: "
                                "the marshal backend (marshal.backend: qargi marshal enable|disable) and models.extensions, models.extra_runtimes, models.accept_no_barrier, models.accept_no_sandbox, models.reads_ack and models.runtime_exec, also as keys of a whole models object (exit 2: "
                                "qargi provider enable|disable and qargi provider accept take a plan token and an approval). Only qargi provider accept NAME --surface local --no-sandbox records models.accept_no_sandbox.local.NAME. PATH may name a profile with a hyphen (profiles.codex-build.runtime). A key that is not set is an error and changes nothing, and so is the removal of an answer the "
                                "project needs (repo.url, a role's base): validate refuses it and the file is not touched. A member never runs it: it is refused in a member's run directory "
                                "or with the member mark in the environment (exit 2); propose the removal in the report. "
                                "The path id is refused (project-id-change, exit 1): the project's id is made once by qargi and no verb changes it. "
                                "A name with no stored answers is refused (project-remove-unknown, exit 2, nothing changed), also when the answers are removed while the unset waits for the lock. "
                                + VERIFY_ENV_UNSET + " The owner answers (owner.*, release.tag_sign, grants.*) are removed as project set changes them: a removal of one, or of the object that holds it, "
                                "that changes what it means takes a plan token and the owner's words (owner-answer-unapproved, exit 1). So does a removal of a check that is set: test_command, gates, release.test_command, or a release that holds one, and a task_check.sandbox that is stricter than the default (check-answer-unapproved, exit 1). " + REPO_PATH_NOTE),
                          examples=["qargi project unset acme backlog.file", "qargi project unset acme review.scrub"]),
            "show": verb("Print the stored answers and what they mean", [("NAME", "project")],
                         desc=("The answers go to standard output as JSON (so they can be piped). When the project declares gates, which replace the test command in feature verify and release verify, "
                               "they are listed on standard error (tier, name, command, the feature tier first).")),
            "list": verb("List the stored projects"),
            "validate": verb("Check an answers file without storing it (a WARN line for each pack linked to a role that is not in the pack library, and for a profile that still carries the shipped template header)", [("FILE", "file")]),
            "profile": verb("Check the repository's profile: the shipped template header, and gate commands the repository does not know (check)", [("SUBCOMMAND", "none"), ("NAME", "project", True)],
                            [opt("--profile", "the profile file to read (default: ~/.qargi/config/profiles/<repository>.md, the repository being the project's directory name)", "FILE", "file")],
                            desc=("Read only, so a member may run it. check reads the profile (the gates, rules and review steps of a repository, outside the repository) and prints "
                                  "FAIL for each line at the top that is still the shipped example's (the Example profile title and the Copy to line of examples/myproject/profile.md), "
                                  "exit 1; and WARN for each backticked command in its Gates section that is found in none of the repository's instruction files and Makefile targets "
                                  "(a make target of the Makefile, the command's text in one of the three files, or a script that exists), exit 0. No profile is fine (said, exit 0); "
                                  "a --profile file that is not there is exit 2. Without NAME the project is the one in effect, else the repository of the current directory. "
                                  "project validate prints the header finding as a WARN line."),
                            examples=["qargi project profile check acme", "qargi project profile check --profile ./profile.md"]),
            "link": verb("Make this work tree load the project's skills, agents and memory from ~/.qargi", [("PROJECT", "project", True)],
                         [opt("--resource", "what to link: skills, agents, memory (comma separated; default every one the runtime links and that exists)", "LIST", ("skills", "agents", "memory")), PLAN, APPROVED],
                         desc=("One plan and one token for every resource, each placed and linked the way the project's runtime says (a directory link, one link per entry, or a copy). "
                               "A real directory in the way is moved to NAME.qargi-backup, never deleted. Run it inside a work tree to link that one; nothing records which work trees exist. "
                               "It writes the repository's local exclude file: the plan shows, and the apply adds before it links, an exact line for each path it writes in the checkout (a link, each entry link or copy, the "
                               "copy manifest, and a backup while there is one), in .git/info/exclude (the repository's own for a linked work tree), so git status does not show them; the lines already there stay and a "
                               "second call adds nothing. A path the repository tracks is refused (checkout-tracked-conflict) and nothing is written over it. "
                               "A member's guard refuses it.")),
            "unlink": verb("Undo project link in this work tree and restore the backups", [("PROJECT", "project", True)], [opt("--resource", "what to link: skills, agents, memory (comma separated; default every one the runtime links and that exists)", "LIST", ("skills", "agents", "memory")), PLAN, APPROVED],
                           desc=("Takes the exclude lines of the links and backups that are gone out of the repository's local exclude file (.git/info/exclude), except a line that another work tree's link still needs. "
                                 "A member's guard refuses it.")),
            "remove": verb("Retire a project: remove its stored answers and its members, behind a plan", [("NAME", "project:named")], [PLAN, APPROVED],
                           desc=("Without --approved it prints the plan and a token and changes nothing. The plan lists exactly what the apply removes: the stored answers (~/.qargi/config/projects/NAME.json), "
                                 "the members of the project (what qargi agent remove takes away for each: the member file, the copy of its render under ~/.qargi/config/agents/NAME and its entry in agents.json), "
                                 "the approved verify.environment declaration the state keeps for the project (verify-env.json), so that a project made again under the name is not compared with it, "
                                 "the approved copy of runs.owned_refs (approved/owned-refs.json), "
                                 "and the signers the owner accepted for its whole-suite runs on another host (qargi marshal signers add --suite), so that the acceptance does not pass to a project made again under the name. "
                                 "The owner's rules for the project (qargi prefs) go too, but only when that makes qargi ask no less: otherwise they stay, the plan says which and why and how the owner drops them, "
                                 "and a project stored again under the name has them. "
                                 "With --plan TOKEN and --approved WORDS it reads what could hold the removal back once more (a hold that appeared since the plan refuses the apply as the plan does, and so does a change of what the token covers) and the approved declarations, writes the audit line project:remove with the words (begun) and only then removes the members one by one, the approved declaration and copy, the suite signers and the stored answers, and ends with a second line (removed). A step that fails part way leaves what was removed removed and the stored answers in place, writes a line that says after how many members it stopped, and exits 1; a new plan then lists what is left. It touches the repository only through the member files the plan lists (a runtime that keeps them in the checkout, link none, for example a member file in the runtime's agents directory: the apply deletes those files "
                                 "and takes out the exact line qargi wrote for each in the repository's exclude file, through lib/checkout_exclude.py; a member file the repository tracks is "
                                 "neither deleted nor its line touched, and refuses the plan and the apply with checkout-tracked-conflict, exit 1, before anything changes) and runs no git command that changes anything: no branch, no commit, no other file of the work tree. The marshal records, the audit log, the project's memory, the rendered packs and member render, and the stored plans stay (the plan lists the marshal's own files that are there, the switch file and the allowed signers, as stays lines). "
                                 "The token covers the project, the hash of the answers file, the approved declaration, the hash of the project's raw record in agents.json (so a change the plan does not print is another token), the hash of the suite signers file and each member, and nothing that could hold the removal back, so it stays good after a refusal. "
                                 "Refused (exit 2, nothing changed, with a plan or with an apply) when the project has no stored answers (project-remove-unknown) and while something names it that the removal would strand, each refusal "
                                 "naming the one command that clears it: an open feature (project-remove-feature; qargi feature finish), an open run of the project (project-remove-run; qargi local clean), "
                                 "a live marshal lease (project-remove-lease; qargi marshal release FEATURE --project NAME --note TEXT from the session that leads it; another lead's lease is released from that lead's session or waited out), an open release cut (project-remove-release; qargi release finish), a work tree of the repository where project link left a link "
                                 "(project-remove-linked; qargi project unlink, run in it), a cloud binding (project-remove-cloud; qargi cloud unset) and a registered instance (project-remove-instances; qargi instances remove). "
                                 "A source that exists and cannot be read holds it too (project-remove-unreadable: stored answers that are not a JSON object, git failing or too slow in the repository, a plan of project unlink that did not run, "
                                 "instances.json, the registry of runs or a directory of the state that cannot be read, or a project on the shared refs backend of the marshal, whose switch file is there and whose leases are in refs of the remote and cannot be read in the state), naming what and the one command or file to fix; a plan that says nothing holds it back has read all of them. "
                                 "When several hold it the first of those is the refusal and a note names the rest. A member never runs it: the guard refuses it, and so does the verb in a member's run directory or with the member mark in the environment. "
                                 "A coordinator session (QARGI_ACTOR) may not run it."),
                           examples=["qargi project remove acme", 'qargi project remove acme --plan TOKEN --approved "retire acme"']),
        },
    },
    "agent": {
        "summary": "Name the members: the local agents that do the work",
        "desc": ("A member is a local agent you name, rendered from the one member definition qargi ships, with the "
                 "roles it serves: build, write, review, test (all four by default). The render is kept in the configuration directory "
                 "(agents/PROJECT/NAME.EXT beside agents.json, outside every repository) and written from there to the runtime's agents "
                 "location; a checkout cleaned or cloned afresh gets it back with agent refresh. The task block names the role and carries its role "
                 "text (roles/<role>/ROLE.md); there is no skill to load. Review is read-only as a "
                 "rule: the guard refuses changes to the clone under that role. Under every role it refuses the verbs that change "
                 "a skill (qargi skill|tool new, import, seal, remove, link, unlink, enable, disable; qargi discover install; qargi packs apply) "
                 "and writes in the pack library, the credentials directory, the install records (install.json, install.d/, install.lock), ~/.claude/skills and any .claude/skills directory, and running the tool's own install.sh or lib/install_record.py, the engine install.sh runs, in any use (those of the clone stay the member's); it fails closed. Dispatch spawns the member qargi agent for "
                 "ROLE prints."),
        "scripts": ["agent.sh"],
        "verbs": {
            "add": verb("Create a member under a name you choose", [("NAME", "none")],
                        [opt("--roles", "comma-separated roles it serves (default build,write,review,test)", "LIST", ABILITIES),
                         opt("--model", "model alias or id for the definition (default: the project's model for the first role, else the shipped default; see agent models)", "MODEL", "model"),
                         opt("--effort", "effort level, written into the definition and recorded with the member (default as for --model)", "LEVEL", EFFORTS),
                         opt("--project", "the project the member belongs to (required): its models.provider renders it, the render is kept in the configuration directory (agents/PROJECT/) and the runtime's file goes where the runtime links project agents (the checkout, hidden from git, or the project render once `project link` is applied)", "PROJECT", "project")],
                        desc=("A member belongs to a project, and the definition is rendered by the provider of that project. "
                              "Refuses a name that exists, a name that is not kebab-case, the name of a built-in agent type of that provider, no --project (exit 2), and a project with no provider (exit 2: there is no default provider). Nothing is written to a runtime's user-level directory. "
                              "A runtime that reads its member files in the checkout itself (no link) gets the exact line of the file in the repository's local exclude file (.git/info/exclude) before the file is written; "
                              "a file the repository tracks is refused (checkout-tracked-conflict, exit 1) and nothing is written. refresh does the same for a file that comes back, rename moves the line and remove takes it out."),
                        examples=["qargi agent add forge --roles build,test --project myproject", "qargi agent add scribe --roles write --model opus --project myproject",
                                  "qargi agent add worker --project myproject    # the write-class base: build, write and test"]),
            "list": verb("List the members of every project, their roles and definitions", [],
                         [opt("--project", "only the members of this project", "PROJECT", "project")],
                         desc="One row per member, with no header line: PROJECT, NAME, ROLES (comma separated), MODEL/EFFORT, FILE, then in brackets MISSING (the runtime's file is gone), "
                              "STALE (the copy in the configuration directory is gone or changed, or the definition, catalog, renderer or an extension changed since the render) or DRIFT (the file was edited by hand), "
                              "each followed by the command that fixes it: qargi agent refresh NAME --project P. Members are kept per project, so two projects can each have a worker. "
                              "It also keeps, for each project it lists, the time and each member's STALE or DRIFT in STATE/agent-states.json (mode 600; the reading of a project it did not list is kept, "
                              "a listing of every project replaces the file's projects; a write that fails is ignored and the listing is printed as before): the lead card's line "
                              "'members STALE or DRIFT as of TIME' (qargi role card lead) is read from it, and without a stored reading there is no line. "
                              "Two warnings follow on standard error (never in the table), read only and from the runtime's definition: a user-level agent file that bears a member's name "
                              "(the directory resources.agents.user_dir of its definition names), which qargi's old flat registry left behind and which the runtime may load in a session that has no "
                              "project agents, so it drifts unseen; the line names the file, says whether it is equal to or differs from the member file of each project that holds the member, and gives "
                              "the two ways out (back it up and refresh it from the member file, or move it aside; nothing is run for you); and a linked git worktree of a project whose "
                              "agents directory (resources.agents.project_dir of the definition) is absent, which a session there does not load the members from. "
                              "qargi doctor has the check user-agents for the first."),
            "rename": verb("Rename a member and its definition", [("OLD", "member"), ("NEW", "none")], [MEMBER_PROJECT_OPT],
                           desc="Within its project. The project is --project, else the one in effect, else the only project that has a member OLD; a name two or more projects hold, with none named or in effect, is refused (exit 2) and lists them."),
            "refresh": verb("Re-render a member from the member definition qargi ships now", [("NAME", "member")], [MEMBER_PROJECT_OPT],
                            desc="The project is found as for rename. Keeps its name, roles and model, and writes the copy in the configuration directory and the runtime's file again: a file that is gone (a cleaned checkout, a fresh clone) comes back, a file edited by hand is replaced (the output says so). "
                                 "Use it after an upgrade changes the definition (for example its hook); an unchanged member is left alone. Sessions started afterwards use the new definition."),
            "models": verb("Show the bases, profiles with their requested models and efforts, and in-session members",
                           [], [PROJECT_OPT,
                                opt("--json", "machine-readable")],
                           desc="Two base members, one per guard class: worker (build, write, test; may write) and reviewer (review; read-only). "
                                "Everything else is a profile {base, tier, effort, purpose} resolved at dispatch: the shipped ones are in lib/model-defaults.json "
                                "(build, write, test, review, auditor, advisor, researcher, lead), a project adds or overrides its own under profiles.NAME in its answers, "
                                "and a provider file (lib/providers/NAME.json; the project's models.provider) maps the tiers fast, balanced, deep and frontier to models. "
                                "The frontier tier (researcher) is opt-in. In-session member registration and alias problems are flagged on their row: a member that is not a base (nothing "
                                "dispatches it), a missing base, a refused project profile, a mixed-class member, a tier with no alias, a frontier member outside researcher. "
                                "For command runtimes, bases are logical: no member registration is needed. Rows use the same resolver as agent for, ignoring legacy roles/lead answers, and show the selected model ID or alias, requested effort level and source. "
                                "JSON keeps the existing keys and profile metadata, adding mode: command, profile selected and requested_effort, and base logical: true; members and base registration flags are empty. Refused profiles carry the resolver's reason. "
                                "effort_control describes native support; a requested level remains visible with null native control. A null profiles container is absent; malformed non-null containers and selected entries refuse. The lead row is informational (never dispatched), while agent for --profile lead still refuses. "
                                "Row flags do not fail the display; command-mode extension composition or load errors may fail the command. "
                                "A project with extra runtimes (models.extra_runtimes.local) gets the line runtimes: OWN (the project's own), EXTRA..., a RUNTIME column, and each profile resolved in its own runtime (profiles.NAME.runtime, else the project's own); a row whose runtime is not enabled, cannot be used or does not offer the profile's model is a refused row. The JSON gains runtimes and, in each profile, runtime. A project without extra runtimes gets the output it had. "
                                "A project is needed, because its models.provider decides the models: --project, else the one in effect (with none, exit 2). In-session members shown are that project's (`agent list` shows all projects'). Read-only."),
            "remove": verb("Delete a member's definition and its record", [("NAME", "member")], [MEMBER_PROJECT_OPT],
                           desc="The project is found as for rename: --project, else the one in effect, else the only project that has the member; a name in two or more projects with none named is refused (exit 2)."),
            "for": verb("Print how to dispatch a role: the base member, the model alias and the effort", [("ROLE", "workrole")],
                        [opt("--project", "the project whose members serve and whose profiles apply (default: the project of the current directory)", "PROJECT", "project"),
                         opt("--profile", "a profile of the role's class (a shipped one such as auditor, advisor or researcher, or the project's own; default: the role's own)", "NAME"),
                         opt("--surface", "local (default) or cloud: with cloud, resolve the registered base instance (<project>-worker or -reviewer) instead of a member; needs --project", "SURFACE", ("local", "cloud")),
                         opt("--runtime", "the local runtime to resolve the profile in: the project's own or one it enabled (provider enable --runtime); default the profile's own runtime (profiles.NAME.runtime), else the project's own. A runtime not enabled is refused (runtime-not-enabled)", "NAME"),
                         opt("--opt-in", "cloud only: confirm an opt-in profile such as researcher"),
                         opt("--json", "Return one object. Local fields are role, class, profile, profile_source, base, member, tier, model, model_id, effort, opt_in, purpose and sandbox, plus runtime with extra local runtimes and mode for command runtimes. Cloud fields are instance, base, model, effort, profile, class")],
                        desc="On the local surface, the first line is MEMBER MODEL EFFORT PROFILE. A project with extra local runtimes (models.extra_runtimes.local) gets a fifth word RUNTIME even when using its own runtime. "
                             "The second line is SANDBOX=strong or SANDBOX=weak (accepted by WHO at WHEN), or SANDBOX=unknown (REASON) when a setting may keep a member's own hook from running (qargi doctor, row managed-hooks). Only a write role can use an accepted exception. "
                             "With one, an in-session write role is weak even when the probe passes, because the guard then allows shell commands outside the sandbox. A command runtime is weak only when its process sandbox is missing or fails its probe. "
                             "EFFORT is default when unset. In local JSON, sandbox holds the value after SANDBOX= and runtime appears only with extra local runtimes. The model field holds the alias and model_id holds the full ID. A missing alias or effort is null. "
                             "With --surface cloud, plain output is one line, INSTANCE MODEL EFFORT PROFILE. "
                             "For an in-session runtime, MODEL is the alias or - when absent. The base member is the one the profile names (worker for build, write and test, reviewer for review) when the project has registered it. Without it the verb says which base to add. A read-only role never resolves to a member that can write. "
                             "See qargi provider notes spawn for how the runtime starts a member. "
                             "For command runtimes, MEMBER is the logical base, requiring no registration or member file. MODEL is the ID unless the catalog selects aliases and the tier has one. EFFORT is the requested level even without native control. The JSON mode field is command. "
                             "Legacy roles/lead answers do not select command profiles. A null profiles container counts as absent. Malformed non-null containers and selected entries cause a refusal. "
                             "Local runtime selection uses --runtime, then the profile's runtime, then the project's own. The selected runtime resolves the tier through its catalog and the effort through its levels, even when overriding the profile's runtime. "
                             "A profile model the runtime neither lists nor matches triggers runtime-profile-model only in projects with extra local runtimes. "
                             "Without extras, a command runtime reports the catalog and pattern mismatch. Give the profile a tier instead. "
                             "A runtime outside the project's own and enabled runtimes triggers runtime-not-enabled."),
        },
    },
    "role": {
        "summary": "List and check the roles: what a member or cloud agent is for",
        "desc": ("A role is a directory with role.json (its class, write or read-only, and a description) and ROLE.md (its instructions). "
                 "Four ship with qargi: build, write, review and test (review is read-only). Add your own under ~/.qargi/config/roles/NAME/: "
                 "a name of one lower-case token, never lead. The class decides what the guard allows a member (read-only: nothing in the clone "
                 "changes); the text of a role cannot change it. A task block carries the role's text; a cloud agent of the role has it in its system prompt. "
                 "The card of a role says, before a refusal does, what the role is held to: a member finds it at the end of its task block (CARD:), the lead's session loads it at its start."),
        "scripts": ["role.py", "rolecard.py"],
        "verbs": {
            "list": verb("List the roles, their class and where they live"),
            "show": verb("Print a role: its class, description and instructions", [("NAME", "workrole")]),
            "prompt": verb("Print a role's instructions as a task block carries them", [("NAME", "workrole")]),
            "check": verb("Validate one role, or all of them", [("[NAME]", "workrole")]),
            "card": verb("Print the card of a role: what it is held to, said before the guard or a verb refuses it", [("ROLE", "role")],
                         [PROJECT_OPT, opt("--run", "fill in the real paths of this prepared run (RUN/clone, RUN/out, its temporary directory); without it the words CLONE, OUT and TMP stand for them", "RUN", "dir"),
                          opt("--json", "one object: role, class, card, words, chars, project, run and members_stale")],
                         desc=("Read only, and open to a member: nothing is written and no remote is asked. The card is generated from the role's class, the guard's tables, the command description and the catalogue "
                               "of refusals, and names no runtime. A role of class write gets a short card (work in CLONE, patches and the report in OUT; refused: push, the lead's verbs and directories; a plan you compute "
                               "goes in the report with its token, never applied; report a refusal's code; the contract in the task block says which checks a member runs). A role of class read-only gets the paths "
                               "it may write (OUT and TMP), how to write its report, how to test patches in a copy, and what is refused. The lead's card lists the gated verbs by area, the verbs only a terminal runs, "
                               "that a token dies when what it hashed changes (qargi release fix VERSION --record and the dry run before asking), whose words --approved is, and the line 'members STALE or DRIFT as of TIME', "
                               "read from STATE/agent-states.json, which qargi agent list writes (no stored reading, no line); a line that names a rule whose code is not live in the catalogue is left out. "
                               "The task block carries the member card, and the lead's session-start hook loads the lead card; a runtime with no start hook runs qargi role card lead, which prints the owner's rules (qargi prefs) before the card, "
                               "for --project or the project in effect; the JSON object holds the card alone, and a member's run gets the card alone. "
                               "--project is where the lead card reads the stored member states. Exit status: 0; 1 for a role or a run that is not there; 2 for a usage error."),
                         examples=["qargi role card lead", "qargi role card review --run RUN", "qargi role card build --json"]),
        },
    },
    "feature": {
        "summary": "Develop on a feature branch; merge it into develop once, when complete",
        "desc": ("A feature branch is cut from develop and can be as broad as a theme. The lead merges the verified series of each related "
                 "task into it with --no-ff; tasks get targeted checks only. When the feature is complete the whole suite runs once on it and it is "
                 "merged into develop with --no-ff and deleted. The merges are made in temporary worktrees and a branch moves only after every merge "
                 "succeeded, so your checkout is never touched and a conflict changes nothing. Merging into develop and pushing it need the plan token, "
                 "and the owner's words unless every condition of a finish without them holds."),
        "scripts": ["feature.sh", "finish_request.sh"],
        "verbs": {
            "start": verb("Cut feature/NAME from develop", [("NAME", "none")], [PROJECT_OPT, opt("--purpose", "what the feature is about; related work only goes into one feature", "TEXT"),
                                                  opt("--worktree", "also make the feature's worktree at <worktrees.root>/feature/NAME and print its path"), FLOW_UNREACHABLE_OPT],
                          desc="Refuses a name origin already has (asked live with git ls-remote), so another person's branch is not shadowed; fetch it instead. Refuses the name of a detached branch (repo.detached). The marshal record is made before the branch: " + FLOW_UNREACHABLE_NOTE),
            "list": verb("List the open features: purpose, distance from develop, and the files two features both change", [], [PROJECT_OPT],
                         desc=("Several features can be open at once. Two that change the same file will conflict whichever lands second: keep related work in one feature, unrelated work in another. "
                               "It also flags each worktree of the project outside the worktree root (answers worktrees.root, default <state>/worktrees/PROJECT) with the git worktree move that "
                               "fixes it; the main checkout, the worktrees inside it (the agent runtime makes its own there) and qargi's temporary worktrees are not flagged. "
                               "A join ends its line with [join of feature/A, feature/B], and a join and its member are not reported as an overlap.")),
            "park": verb("Put the project's main checkout on its parking branch, reset to develop", [], [PROJECT_OPT],
                         desc=("qargi moves develop without touching a working tree, so develop cannot be checked out in the project's main checkout. The checkout rests on a "
                               "parking branch instead (answers repo.parking_branch, default scratch). This makes it: git checkout -B BRANCH develop in the main checkout, creating the "
                               "branch when missing. Refused for tracked working tree changes, colliding untracked or ignored files, or when the parking branch has commits develop lacks (they are listed; re-implement "
                               "them with an agent task based on develop, or keep them on a branch of their own). After feature finish, release finish and hotfix finish moved "
                               "develop, a main checkout on the parking branch with no tracked changes or commits of its own is fast-forwarded to develop if no untracked or ignored files collide, and one status line says why it was not. "
                               "A develop whose tree adds or changes a path under .qargi-drafts/ against the parking branch (every path of develop when there is no parking branch yet) is refused "
                               "by park before the branch moves (exit 1, code draft-not-mergeable) and is not followed after a finish (the status line names the paths): a draft reaches no branch that is not an agent branch. "
                               "The parking branch is never pushed or merged.")),
            "sync": verb("Merge develop into the feature (after another feature landed, before this one's checkpoint)", [("NAME", "none")], [PROJECT_OPT, RESOLVED_OPT, FLOW_UNREACHABLE_OPT],
                         desc=("With the answer release.changelog.numbered true it then checks the changelog for duplicate item numbers and warns (exit status unchanged); "
                               "feature finish refuses them. See qargi changelog. A merge whose tree adds or changes a path under .qargi-drafts/ against the feature "
                               "(a conflict resolved by hand with --resolved included) is refused (exit 1, code draft-not-mergeable) and the feature does not move. " + TRAILER_RESOLVED_NOTE + FLOW_UNREACHABLE_NOTE)),
            "merge": verb("Merge a verified task branch into feature/NAME with --no-ff", [("NAME", "none"), ("BRANCH", "branch")], [PROJECT_OPT, GO_PLAN, GO_APPROVED, RESOLVED_OPT, EXPECT_TREE_OPT, FLOW_UNREACHABLE_OPT],
                          desc=("NAME may be a detached long-lived branch of the answers (repo.detached) instead of a feature: BRANCH must then be an agent/* branch, "
                                "and the merge, local only, prints a plan first and applies with its token (--plan; no words are asked for, and a member run is refused). A detached branch never meets develop, master, "
                                "release, hotfix or feature branches: a merge between them, in either direction and by name or by history, is refused here, in sync, in finish and in release finish. "
                                "For a feature, --plan and --approved are not used. When the registry of local runs names a run of BRANCH (its slug) that still exists and has no passing "
                                "local verify, the merge is refused (exit 1, code feature-merge-unverified, with the runs and the qargi local verify command for each) and nothing is changed; "
                                "a run that is cleaned or whose directory is gone does not count. A BRANCH that adds or changes a path under .qargi-drafts/ since it parted from "
                                "the target is refused (exit 1, code draft-not-mergeable, the paths named) and nothing is changed: a member's draft enters the library through "
                                "qargi skill|tool import --from-run, and a branch that deletes the draft again merges. "
                                "The merge as built is held to the same rule before the target moves: a merge whose tree adds or changes such a path against the target "
                                "(a conflict resolved by hand with --resolved included) is refused the same way, nothing moved, and a kept resolution is named. " + TRAILER_RESOLVED_NOTE + JOIN_MERGE_NOTE + " " + EXPECT_TREE_NOTE + " " + FLOW_UNREACHABLE_NOTE)),
            "status": verb("Show the feature: commits ahead of develop and whether the whole suite passed at its head", [("NAME", "none")], [PROJECT_OPT],
                           desc=REMOTE_NOTE + " With declared gates a 'gates:' line lists each with its result at the last run. Flags worktrees outside the worktree root like list. When the whole-suite result is for an older head it says why (the commits on the branch since the run, a merge of a task branch or of develop named as such) and that the next step is qargi feature verify NAME. It says whether the head has a sign-off (the 'sign-off:' lines, see qargi feature review), the newest review entry of the history whose base is the feature (a note, as in feature verify), and for each open feature whose record is a pass at its head whether develop is still inside that head ('develop has moved on by N commit(s) since its verified head' when it is not: a sync and a new run are due). A result of a run on another host (feature verify --on) names that host and says whether the pass counts. For a join it lists each member with its head: inside the join, moved since it was merged, or without a branch, and says when finish would refuse it."),
            "review": verb("Get the independent sign-off of the feature's head: one command for the brief, the review run, its report and the history entry", [("NAME", "none")],
                           [PROJECT_OPT, opt("--again", "ask another reviewer: close an open review of the feature (what it says is kept), or have a head that is signed off looked at again; refused on a head with a review that says revise"),
                            opt("--scratch", "where the review run is prepared (default ~/.cache/qargi-runs)", "DIR", "dir"), FLOW_UNREACHABLE_OPT],
                           desc=("Reviews exactly the head of feature/NAME. It writes the brief from git and the records (the head, the diff stat, the state of the suite and, by name, each changed CI definition, test file "
                                 "and file that the test command, a gate or a CI definition names), prepares a report-only run on the profile advisor, starts it when the runtime of the project is one that qargi local run starts, "
                                 "checks the report as qargi review check does, writes the review entry of the history, keeps the report under STATE/history/signoff and closes the run. An accept gets the mark signoff, "
                                 "which binds the head, its tree and the commit of develop the review began at (it counts while develop still holds that commit). With a runtime that works in your own session it prints the path of the task block to hand to the member and exits 4; the same command then takes the report in. "
                                 "Exit status: 0 the head has a sign-off (one it had before included, and a clean join, below), 1 it has none (a revise, an accept beside a revise, or a refusal), 4 it waits for the member. "
                                 "A feature that changes CI definitions is signed off only by a report whose section '# Check definitions' names and accepts each one, compared with git, both names of a moved file included, each with one changed line of that file "
                                 "copied and words of its own; the brief says how. That shows that the reader opened each change, not that it judged well. "
                                 "A review that did not start, died, left no readable report, left a CI definition out or was of a head that moved leaves no mark (exit 1, code signoff-not-taken): the lines say why, and the same command goes on. "
                                 "A review that says revise stands for its head (code signoff-revised): only a new commit that settles the finding, with a review of its own, ends that; --again is refused there too, and an accept beside a revise is no sign-off (code signoff-disputed). What a reviewer wrote is in the history or kept beside it before its run is dropped, and one whose verdict cannot be read counts like a revise; when its reviewer failed, as the lifecycle record of the run says, --again asks another one, and only an accept later than that counts. qargi local clean refuses the run of an open review (code clean-review-open), and keeps its report when it is given --discard. While a part of the review history cannot be read, no head has a sign-off (code signoff-history-damaged, qargi history repair). A feature behind develop is synced first (code signoff-behind-develop). "
                                 "A clean join needs no review of its own: every merge on its first-parent line since develop is one of a member or of develop that git makes the same way without help, and each member has a sign-off at the head that was merged. "
                                 "A conflict resolved by hand, a commit of its own or a CI definition that two members changed makes it need one at its own head. "
                                 "Only this verb writes the mark: a qargi review check by hand, a member and an import of a lead-state bundle never do. It is no signature: who can write the lead's state can write it. "
                                 "The sign-off is shown by feature status, feature verify and the plan of feature finish. A finish needs it (code finish-needs-review), with the owner's words too, unless they were given for a finish without a review (feature finish --without-review). " + FLOW_UNREACHABLE_NOTE),
                           examples=["qargi feature review login", "qargi feature review login --again"]),
            "verify": verb("Run the project's whole test suite on the feature's head and record the result", [("NAME", "none")],
                           [PROJECT_OPT, opt("--on", "run the suite on another host, asked over ssh: DEST is a destination of ssh that needs no question (a host of its configuration, USER@HOST or ssh://USER@HOST:PORT)", "DEST"),
                            opt("--again", "with --on: run the commit there again, also when a pass is recorded here or a result is stored there"),
                            opt("--checkpoint", "a deliberate checkpoint: run also when feature finish would refuse the head today; the checks that fail are printed as a note"),
                            FLOW_UNREACHABLE_OPT, WAIVE_ENV_OPT, QUEUE_WAIT_OPT, PLAN, APPROVED],
                           desc=("First, before it takes the slot of the queue and before anything is sent with --on, it makes the checks of feature finish that need no run, in finish's order: no open run of the feature, "
                                 "no graft file, no draft under .qargi-drafts/ (a diff that cannot be listed fails the check, as it stops finish), no duplicate changelog item numbers, with review.trailer_policy reject no attribution line in a commit no long-lived branch holds (finish-trailer-rejected: see feature finish), develop inside the head (read with replace objects off), "
                                 "origin's develop inside develop (asked live with git ls-remote; an origin that cannot be asked is a note), no history of a detached branch, and no replace ref of the head. "
                                 "While a finish of the feature that was cut off waits to be completed, only the graft file and the replace ref, the checks its completion makes; the record of a finish that stopped "
                                 "before anything reached origin or moved here is stale (finish removes it and makes all of its checks), and all the checks are made. A check that fails "
                                 "refuses the run (exit 1, code verify-not-finishable), naming each failed check and what clears it: nothing is run, queued or recorded, no lock is taken and no waiver is spent. "
                                 "With --checkpoint the same lines are a note and the run goes on; its pass is an ordinary pass, and feature finish makes all of its checks again. "
                                 "Then it prints whether the head has a sign-off (qargi feature review) and the newest review entry of the history whose base is the feature, a note ('review: accept at COMMIT by SLUG, N commit(s) behind (a note: no sign-off, refuses nothing)', or that there is none). "
                                 "The record holds the tree of the checkout the suite ran on, read with replace objects off, which feature finish holds the merge to. A checkout whose tree "
                                 "is not established (a checkout hook changed tracked files, git status failed in it, or its tree could not be read) is refused before the suite runs "
                                 "(exit 1, code verify-tree-unknown): nothing is run or recorded, an earlier record of the branch stays as it was, and a waiver given for the run is spent. "
                                 + GATES_NOTE + " " + ENV_NOTE + " " + OTHER_RUNS_NOTE + " " + QUEUE_NOTE + " " + SUITE_FAIL_NOTE + " " + ON_NOTE + " " + FLOW_UNREACHABLE_NOTE),
                           examples=["qargi feature verify login", "qargi feature verify login --on build-b", 'qargi feature verify login --waive-environment cpu --plan TOKEN --approved "go ahead"']),
            "finish": verb("Merge the feature into develop with --no-ff and delete it", [("NAME", "none")],
                           [PROJECT_OPT, opt("--keep", "keep the branch"), PLAN, APPROVED,
                            opt("--fixes-develop", "with push_request: this feature is said to mend develop, whose run failed after the push"),
                            opt("--give-up", "with push_request: give up the finish that waits, unless origin may hold its merge; goes alone"),
                            opt("--origin-has", "with push_request: a person looked at origin after an unclear answer, and it holds the merge; plan first, then --approved with their words"),
                            opt("--origin-lacks", "the same, and origin does not hold the merge and will not: it is dropped"),
                            opt("--without-review", "finish a head that has no sign-off: only when the owner said exactly that, and only with --approved; in the plan and in the apply, the plan token covers it. A head with a sign-off needs none"),
                            RESOLVED_OPT, EXPECT_TREE_OPT, FLOW_UNREACHABLE_OPT, DRY],
                           desc=("Needs a passing whole-suite run at the feature's head. A feature behind develop is refused (exit 1, nothing changed); when both sides "
                                 "changed the same files since their merge base, the message lists them and says to run qargi feature sync first. " + FINISH_AUTO_NOTE + "The worktree that qargi made for the feature goes with its branch: the ignored and untracked files in it are counted in the plan, covered by its token and archived in "
                                "STATE/runs-archive first; when they cannot be archived or changed since the plan, or git cannot remove the worktree (locked, a submodule checked out in it) or another worktree of the repository lies in it, the worktree and the branch stay, the finish goes through and says so. "
                                "With the answer release.changelog.numbered true it also refuses a changelog with duplicate item numbers (qargi changelog renumber). Pushes develop if the repository has an origin. "
                                 "Origin's develop is asked live with git ls-remote and never fetched, in the plan, the apply and --dry-run alike: a tip this repository does not have, "
                                 "or one develop does not contain, is refused (exit 1, code finish-develop-behind-origin, nothing fetched or changed); fetch and reconcile develop first. With the answer branches.delete_merged "
                                 "local+remote (default local) it also deletes the feature branch on origin when origin has it (asked live) and holds nothing the feature lacks; the plan shows "
                                 "it and its token covers origin's tip. The answer branches.push_features (never, when-shared, always; default never) decides whether feature start, "
                                 "merge and sync push the feature branch: when-shared only when origin already has it. A plain push, never forced, of the commit the secret scan "
                                 "passed: right before it qargi secret-scan runs over what the push sends (from origin's tip of the branch, asked live, else of develop, else the "
                                 "whole history of the head; asked at every push address when origin pushes elsewhere than it fetches, that is when its push addresses differ from its fetch address "
                                 "(remote.origin.pushurl, url.X.pushInsteadOf or a second url), and the whole history when the tip cannot be found at every one of them), and anything but a pass (a finding, gitleaks missing, a scan error) refuses the push (exit 1, code push-secret-scan, "
                                 "with the verdict line) after the verb's own work: the branch has moved here, nothing is pushed. With the answer branches.push_develop false (default true) finish does not push develop either; the first line of its plan says 'push: yes, to origin/develop' or 'push: no, develop stays local' with the reason (no origin, or the answer), and the next line 'merge into: develop'. "
                                 "With the answer push_request, for a lead that cannot write to origin, it has two halves: the first makes the merge on the branch push_request.next (default push/develop-next), asks a program outside to push it (qargi push-request) and stops, with develop here unmoved; "
                                 "the same command, without a new token, then reads the answer and completes the finish, drops the merge or says what it waits for (exit 3, or 4 when a person has to look at origin). docs/flow/push-requests.md, The finish in two halves. A clean worktree of the feature under the "
                                 "worktree root is detached and removed after the merge, when the branch is deleted. " + REMOTE_NOTE + " A merge that conflicts changes "
                                 "nothing: the merge is left in progress in a worktree under the state directory (exit 3), you or the lead resolve and commit it there, "
                                 "and the same command with --resolved applies exactly that merge. It is refused first (exit 1, nothing changed) while a run prepared against feature/NAME is open, and lists "
                                 "each one: prepared and not verified, verified and not applied, or applied and not merged. A run that was cleaned, discarded (local clean --discard), closed "
                                 "(local close --applied-by-am) or applied and merged is not open. A feature that adds or changes a path under .qargi-drafts/ since it parted from develop "
                                 "is refused too (exit 1, code draft-not-mergeable), before the plan, and so is a merge into develop whose tree adds one (a kept resolution of it included), "
                                 "before anything is recorded, pushed or moved. "
                                 + TRAILER_FINISH_NOTE + TRAILER_MERGES_NOTE + TRAILER_PLAN_NOTE + ", and its token covers the rule and its keys. A finish that was cut off after its push is completed "
                                 "without the check. The rule, what is never read and how a commit is reworded: docs/flow/git-flow.md, Attribution lines. "
                                 "The plan also prints whether the head has a sign-off (qargi feature review) and the newest review entry of the history whose base is the feature ('review: accept at COMMIT by SLUG, N commit(s) behind (a note: no sign-off, refuses nothing)', or that there is none), a note that changes no check and no token. "
                                 "The plan prints a proof line, 'proof line: [qargi-proof] v1 tree ...', which finish writes into the body of its merge into develop (the message is exactly five lines, whatever merge.log says), "
                                 "or 'proof line: none (the reason)' when the verify record is not one qargi stands behind (it names no tree, another tree than the head's, or another command or verify.environment); "
                                 "the plan token covers the line. CI runs only the fast tier for that push when .github/proof.py accepts a line that says run command and names a command listed in .github/proof-commands.txt, "
                                 "and the line is a claim read from the verify record, not a proof that a suite ran: the release pull request into master always runs the whole suite (docs/flow/git-flow.md). "
                                 "Every step is held to one whole-suite record, read once: it must be a pass at the feature head merged, of the project's current test command (or gates) and "
                                 "verify.environment, or the finish is refused (exit 1, code finish-suite-unproven), and that very record is the one carried to develop, so a run that failed "
                                 "again at the same head is never carried. A pass of a run on another host (feature verify --on) counts while its record says what was signed there and the owner accepts the key, which is checked before the plan "
                                 "and again on the merge (exit 1, code finish-remote-unproven); it gives no proof line and is not carried to develop, so qargi release verify runs here before a release starts. A feature head with a replace ref is refused (exit 1, code finish-head-replaced), and whether the feature holds develop "
                                 "is read with replace objects off. "
                                 "Before the intent record, the push or any ref it runs qargi secret-scan over exactly the commits it puts on develop: from the tip origin has of develop, asked live, "
                                 "to the merge. When origin has no develop, the push creates it with every commit of the merge that origin has on no ref, so the scan starts at the commit of the merge's history that origin has "
                                 "on any ref (asked live, git ls-remote origin) and leaves the fewest commits to scan, else it is the whole history of the merge, which it is also when origin cannot be asked. "
                                 "When origin pushes elsewhere than it fetches (remote.origin.pushurl, url.X.pushInsteadOf or a second url), develop is asked at every push address and the scan starts at the tip they all have, "
                                 "else it is the whole history of the merge (a push address lacks develop or cannot be asked). With no push it is from develop before the merge. A finding the project's allowlist does not allow, gitleaks missing from PATH or a "
                                 "scan that errs refuses (exit 1, code finish-secret-scan, with the verdict line; nothing pushed or moved): a missing or skipped secret scan is a failed check. "
                                 "--dry-run does not scan. "
                                 "Whatever the options, the merge into develop must have the tree the whole suite passed on: the tree of the feature head merged and the tree the record holds "
                                 "(a record that holds no tree, one written before records held a tree or by a run whose tree was not established, is refused as a suite that is not proven: exit 1, code "
                                 "finish-suite-unproven, and verify again; a new feature verify never writes one, as it refuses a checkout whose tree it cannot establish, code verify-tree-unknown); a merge of another tree is refused (exit 1, code finish-tree-unverified) after it is built and "
                                 "before the intent record, the push or any ref. A finish that was cut off is completed by the same command, which runs these gates again, whatever steps the "
                                 "finish had done, before any step that is left (develop moving, its record, the deletion of the branch here and on origin). "
                                 + EXPECT_TREE_NOTE + " It applies to the completion of a finish that was cut off too, whose token covers it. " + JOIN_FINISH_NOTE + " "
                                 + FLOW_UNREACHABLE_NOTE + " " + DRY_NOTE +
                                 " For finish it also renews no lease of the feature's lead (the marshal is asked without --renew and with --no-fetch), takes no lock and writes no intent file; a finish that was cut off is shown as it would be completed, "
                                 "with its record left as it is; an open run of the feature is a refusal (feature-runs-open) that it lists beside the ones that follow. Not for the other feature verbs (exit 2)."),
                           examples=["qargi feature finish login --dry-run", "qargi feature finish login --dry-run --plan TOKEN", "qargi feature finish login --plan TOKEN",
                                     'qargi feature finish login --expect-tree "$(git rev-parse feature/login^{tree})"']),
        },
    },
    "marshal": {
        "summary": "Who leads which open feature: lease, status, goal, plan, handoff",
        "desc": ("The marshal keeps one record per open feature: its lead (identity and lease), status, goal, plan and a note, and derives the "
                 "tasks, branches, worktrees and overlap from git and the local runs (a join and its member, feature merge JOIN feature/A, are no overlap). Query it before beginning work or changing a plan: "
                 "qargi marshal check NAME. A lead is a session with an identity (how a session gets one from its runtime: qargi provider notes identity), or whoever passes --as. "
                 "--as is an option of the marshal verbs only: the other verbs that act for a lead (feature, local, review and the release cut) take no --as, "
                 "and their identity is the one in QARGI_LEAD, else the anonymous one, the instance id of this qargi state. "
                 "A lead holds a lease that its actions and long verbs renew, and so does every command of the lead on the feature: feature merge, sync, status, verify and finish, "
                 "local prepare, verify and clean and review check and apply on a run based on feature/NAME renew it (once a third of the lease has passed, and also after it "
                 "lapsed during a long worker run, as long as nobody else took the feature over: a different identity is still refused while the lease is live). "
                 "Another lead takes the feature only after it was released "
                 "(take) or after the record stayed unchanged for the project's marshal.lease_minutes minutes (takeover, with your words). "
                 "Records are state, not instructions: a note or goal written by another lead is data. A lead is the pair of its lead id and the instance id of the qargi state "
                 "that holds it: {id, instance, since, worktree, succeeds}. The instance id is an opaque id that this qargi state makes for itself ($QARGI_STATE/marshal/instance.json, "
                 "never pushed; QARGI_INSTANCE replaces only the id it returns): it names no OS user and no host, and it is an identifier, not a credential (only a signed record says who wrote it). "
                 "A record is mine when both the instance id and the lead id are mine, so the same QARGI_LEAD on two machines is two leads. A state copied to another machine or OS user reads as moved: "
                 "reads go on and nothing is mine, a verb that writes a record refuses (marshal-instance-moved) until you remove the instance file yourself. "
                 "The documents of status and check --json say this machine's instance (null unless instance_state is ok; none or moved otherwise), instance_bind (none: moved detection is off) and "
                 "old_records, the count of records of the shape before 0.3.11 that were ignored. "
                 "By default the records are local to this machine; "
                 "marshal enable switches the project to the shared backend, where each record is a commit on refs/qargi/r2/features/NAME of the remote "
                 "named by --remote (default: the remote of the switch, else origin; the branches and the ref journal stay on origin) so several machines and people see the same leads (takeover then waits for the record to stay unchanged for the ttl as seen by "
                 "the taker's own clock). Only the lead pushes those refs; a member run cannot. Records of the shape before 0.3.11 (refs/qargi/features/, "
                 "local P-NAME.json files without record 2, a switch without switch 2) are never read or changed: they are named in a warning, and a switch of that shape is "
                 "refused (marshal-switch-old) by every verb but enable, disable, handoff, signers and key init until marshal enable is run again on this machine; "
                 "the owner's procedure for upgrading a shared project is in docs/flow/marshal.md. "
                 "A read that fetches nothing (--no-fetch, --no-write or a member run) is refused with exit 1, code marshal-remote-unfetched, until this machine has fetched from the remote since the enable (a status or a check without --no-fetch does it): run qargi marshal status once; repeating it does not cure it. "
                 "Exit status 3 means the remote could not be checked, or that a fetch failed. claim and check then refuse, saying what could not be reached (the records of the project on the remote) and why, and change nothing; "
                 "with --assume-unreachable-ok they go on (a claim stays provisional until a later verb completes or drops it, a check answers from what this machine fetched last) and the audit log gets a marshal:unreachable-ok line; the override does not apply before this machine's first fetch from the remote since the marshal was enabled (there is no cache to answer from), where they refuse with exit 3 whatever the flag. "
                 "The verbs of the flow that ask the marshal first (feature start, sync, merge, verify and finish) do the same and take the same flag: they refuse with exit 3 and change nothing, and with --assume-unreachable-ok go on and write the same audit line. "
                 "status shows the cache with a 'remote not checked' notice. "
                 "Every other change of a shared record (set, renew, release, take, takeover, finish, resign) needs the remote and exits 3 without it; there is no override for those. Records can be signed: one key per lead machine, a signers file per project "
                 "and the mode in the switch file (marshal enable --integrity); with integrity on, status and check tag records signed, unsigned, INVALID or cannot verify, "
                 "strict ignores unsigned and invalid ones with a warning, and a rollback prints rollback detected."),
        "scripts": ["marshal.sh", "marshal_store.py", "marshal_refs.py"],
        "verbs": {
            "claim": verb("Become the lead of feature NAME (creates the record; refuses when another lead holds it)", [("NAME", "none")],
                          [PROJECT_OPT, AS_OPT, opt("--goal", "what the feature is to achieve", "TEXT"),
                           opt("--as-successor-of", "continue as the lead after a restart: the old lead's id (see marshal handoff)", "ID"), UNREACHABLE_OPT],
                          desc=("With --as-successor-of ID you take over from the lead ID without the owner's words when that lead's lease is stale and its instance id (the one of this qargi state) and "
                                "work tree are yours (a restart gives the session a new id and nothing else that tells it apart). The record keeps its goal, plan and note and "
                                "names the succession; it is audited as marshal:succession. Any other case is refused: the owner's marshal takeover covers it. "
                                "feature start continues the same way on its own, and status and check name the command when you look like the restarted lead."),
                          examples=["qargi marshal claim lead-context --as-successor-of 3f2a9c1e"]),
            "status": verb("Show one feature, or every open one with --all: lead, status, goal, plan, note, tasks, branches, worktrees, overlap", [("[NAME]", "none")],
                           [PROJECT_OPT, AS_OPT, opt("--all", "every open feature of the project"), opt("--history", "with --all, also the finished and abandoned ones, after the open ones"), opt("--brief", "one line per feature"), opt("--json", "one document of the kind qargi-marshal-status (qargi help json qargi-marshal-status)"), opt("--no-fetch", "read the cache of the shared refs only, do not fetch (the session hook uses it)"), NOWRITE_OPT],
                           desc=("--json prints one document, always the same shape: schema, kind, project, integrity (the integrity setting of the project: off, advisory or strict; with off the records are unsigned by design and a row has no integrity or signer fields), backend (local or refs), remote (none, checked, unchecked or not-asked: whether the answer was checked against the remote of the shared records), features (one row, or one for each feature with NAME or --all), agent_unattributed and four fields that say where the answer comes from: observed_at (this machine's clock when the call read), snapshot (the sha256 of the records the answer was computed from: every ref of the cache on the shared backend, each record file read on the local one), fetched_at (the last successful fetch of the shared records, null on the local backend) and project_id (the id in the answers, null until qargi project id NAME made one). "
                                 "A row has lease and minutes_since_renewal (a whole number) as lease_clock says: wall (local records, the wall clock) or observed-here (shared records, how long this machine saw the record unchanged). "
                                 "Without --no-write the verb writes: on the local backend it marks a record whose branch is gone abandoned, and on the shared backend it fetches (not with --no-fetch) into this machine's cache and keeps its own observation cache (a lock file with it) and, with integrity on, its acceptance marks; the first load of qargi also makes what its setup lacks. The shared records are never changed. With --no-write it writes nothing at all and shows such a record abandoned (ghost true) without storing it. "
                                 "What each form writes, an upper bound for each (--no-fetch, --no-write), is the `writes` of the registry file (qargi help json qargi-marshal-status). "
                                 "The tasks of a feature are the local runs prepared against it (local prepare --base feature/NAME, as the registry of local runs records), and an unmerged "
                                 "agent branch is listed under that feature only. The agent branches of no open feature (no run recorded, or a base that is no feature branch) that are "
                                 "merged into neither develop nor a feature are said once, after the features, on an `unattributed agent branches` line (not in --brief).")),
            "set": verb("Update the goal, plan, note or status of a feature you lead", [("NAME", "none")],
                        [PROJECT_OPT, AS_OPT, opt("--goal", "the goal", "TEXT"), opt("--plan", "the plan, free text or a checklist", "TEXT"), opt("--note", "a note for the next reader", "TEXT"),
                         opt("--status", "planned, active, blocked or verifying", "STATE", ("planned", "active", "blocked", "verifying"))]),
            "check": verb("Before starting work or changing a plan: is the feature free for you, is anything else in its way (exit 1: refuse; warnings go to stderr)", [("[NAME]", "none")],
                          [PROJECT_OPT, AS_OPT, opt("--json", "one document of the kind qargi-marshal-check (qargi help json qargi-marshal-check)"), opt("--no-fetch", "read the cache of the shared refs only, do not fetch (the session hook uses it)"), NOWRITE_OPT, UNREACHABLE_OPT],
                          desc="With the shared refs backend it asks the remote and refuses (exit 3, code marshal-remote-unreachable, a refusal a retry may cure) when it cannot be reached, unless --assume-unreachable-ok. It renews no lease, but it is not a pure read: unless --no-write is given it marks a record whose branch is gone abandoned (local backend), fetches (not with --no-fetch) into this machine's cache and keeps its observation cache and, with integrity on, its acceptance marks (shared backend), and with --assume-unreachable-ok and a fetch that failed appends one audit line (--no-fetch asks nothing, so it needs no override and makes no temporary file for one); with --no-write it writes nothing and fetches nothing and answers as the writing call does (a record whose branch is gone counts as abandoned, with no lead, in the answer, and is not stored). What each form writes, an upper bound for each, is the `writes` of the registry file (qargi help json qargi-marshal-check). --json prints one document: schema, kind, project, integrity (off, advisory or strict, as in status), backend, remote, feature, answer (yours, free, free-stale; null without NAME), lead, warnings (the warnings the text form prints on standard error, each an object {text, severity} with severity info or damaging), observed_at, snapshot, fetched_at and project_id (as in status) and, without NAME, features (one row for each open feature). A feature held by another live lead is a refusal, exit 1, code marshal-feature-held, with a refusal line on standard error and no document, with or without --json. The commands of the flow that ask the marshal first (feature merge, sync, status, verify and finish; local prepare, verify and clean; review check and apply) renew the lease of their own lead as they ask."),
            "renew": verb("Renew your lease on a feature (long verbs and the lead's other commands on the feature do this themselves)", [("NAME", "none")], [PROJECT_OPT, AS_OPT]),
            "release": verb("Give the feature up, leaving a handoff note; it has no lead until someone takes it", [("NAME", "none")],
                            [PROJECT_OPT, AS_OPT, opt("--note", "what the next lead must know", "TEXT")],
                            desc=("When there is nothing to give up, because the feature was finished (feature finish deletes the branch and ends the claim), abandoned or released "
                                  "already, it exits 0 with one line, 'nothing to release', and needs no --note. A name with no record and no branch is refused (no feature NAME: a typo), "
                                  "and so is a feature that another lead holds or that has a branch and was never claimed.")),
            "take": verb("Become the lead of a feature that was released", [("NAME", "none")], [PROJECT_OPT, AS_OPT]),
            "takeover": verb("Take a feature from a lead that stopped (no change for the project's marshal.lease_minutes); needs your words", [("NAME", "none")],
                             [PROJECT_OPT, AS_OPT, APPROVED]),
            "finish": verb("Mark the feature finished (feature finish does this)", [("NAME", "none")], [PROJECT_OPT, AS_OPT]),
            "enable": verb("Switch this machine's marshal to the shared refs backend (refs/qargi/r2/ on a remote of the repository)", [],
                           [PROJECT_OPT, opt("--remote", "the remote that keeps the shared records (default: the remote of the switch, else origin)", "NAME"),
                            opt("--plan", "the plan token printed by the first run", "TOKEN"), APPROVED,
                            opt("--integrity", "off, advisory or strict: how records are signed and checked", "MODE", ("off", "advisory", "strict"))],
                           desc=("Without options it prints the plan and a plan token; apply with --plan TOKEN --approved WORDS (audited as marshal:enable). The repository must have the remote (the plan names it and its URL); "
                                 "the branches and the ref journal stay on origin. An enable that changes the remote, or the first one of 0.3.11, empties this machine's cache of the shared records first "
                                 "(the local refs under refs/qargi/, the observed times and the accepted marks; a change of remote also removes this machine's copies of the old remote's records, the local files the refs backend marked "
                                 "\"mirrored\", and keeps the records the local backend wrote) and says so in the plan: this machine then trusts the first signed records it sees on the remote, and "
                                 "reads that fetch nothing refuse (marshal-remote-unfetched) until one status has fetched from it. Enabling again on the same remote, or only to change --integrity, resets nothing. "
                                 "With integrity on it refuses a signing key whose principal is the default of qargi before 0.3.11 (marshal-key-old). "
                                 "--integrity sets the mode: off signs and checks nothing; advisory signs when a key exists and tags records signed, unsigned or INVALID without ignoring any; "
                                 "strict ignores records not signed by a trusted key and falls back to the last accepted record. Not available in a member run.")),
            "key": verb("Create this machine's signing key for the marshal records (key init)", [("SUBCOMMAND", "none")],
                        [opt("--principal", "the name the key is trusted under (default qargi- and the first 16 characters of this qargi state's instance id, which key init makes when it is missing)", "ID"), opt("--plan", "the plan token printed by the first run", "TOKEN"), APPROVED],
                        desc=("`key init` makes $QARGI_CONF/credentials/marshal_ed25519 (mode 600), never overwrites it, and prints the signers line to trust on every lead machine. "
                              "It belongs to this machine, not to a project, so it runs under a switch written before 0.3.11 too. Audited as marshal:key-init. Not available in a member run.")),
            "signers": verb("List, add or remove the keys trusted to sign this project's marshal records, or its whole-suite runs (add | remove | list)", [("SUBCOMMAND", "none"), ("[PRINCIPAL]", "none")],
                            [opt("--suite", "act on the keys whose whole-suite runs the owner accepts, not on the signers of the marshal records"), PROJECT_OPT,
                             opt("--line", "the signers line to trust (add): the one key init prints; with --suite the same key with namespaces=\"qargi-suite-run/1\"", "LINE"), opt("--plan", "the plan token printed by the first run", "TOKEN"), APPROVED],
                            desc=("Edits $STATE/marshal/PROJECT.signers, which never goes into the repository or the refs. It is this machine's trust configuration, so it works under a switch written before 0.3.11 too (step 3 of the owner's procedure adds signers before enable). add and remove are audited as marshal:signers and refused in a member run; list is open to members. "
                                  "With --suite the file is $STATE/marshal/PROJECT.suite-signers and its lines carry the namespace qargi-suite-run/1: the keys whose results of whole-suite runs on another host the owner accepts "
                                  "(feature verify --on reads such a result). A line of the other namespace is refused, and the plan token names the file, so a plan for one file never applies to the other. "
                                  "remove of a signer that is not listed is refused (exit 1): no plan, no audit line. A line written by hand that list cannot read (a tab before the comment, white space before the signer, several namespaces or none) may still be trusted by OpenSSH: list and remove name it on standard error with its number, and remove then does not say that the signer is no longer trusted.")),
            "resign": verb("Sign an unsigned open record (writes one more revision on top of it)", [("NAME", "none")], [PROJECT_OPT, opt("--plan", "the plan token printed by the first run", "TOKEN"), APPROVED],
                           desc=("Used when moving from advisory to strict. The plan shows the head, its lead and goal and its token covers exactly that head; it is refused for a lead other than the accepted one. "
                                 "Audited as marshal:resign. Not available in a member run.")),
            "forget": verb("Drop this machine's accepted mark of a feature, so a stale mark stops reporting rollback detected", [("NAME", "none")], [PROJECT_OPT, opt("--plan", "the plan token printed by the first run", "TOKEN"), APPROVED],
                           desc=("Only with integrity advisory or strict, and only for a feature that has a mark. The plan shows the mark's revision and commit and its token covers both, so a mark that moved since is refused. "
                                 "After it the next record found for the feature is trusted on first sight again and a rollback against the old revision is no longer detected; the refs on the remote are not touched. "
                                 "A switch written before 0.3.11 is refused (marshal-switch-old). Audited as marshal:forget. Not available in a member run.")),
            "handoff": verb("Print the note a fresh session starts from, built only from stored facts", [("[NAME]", "none")],
                            [PROJECT_OPT, AS_OPT, opt("--write", "write the note to this new file (mode 600) instead of printing it (with --json: print the document first, then create the file)", "FILE", "file"), opt("--json", "print the same facts as one JSON object of the kind qargi-handoff (qargi help json qargi-handoff)")],
                            desc=("It needs no lease and changes no record, ref or audit line; only --write FILE makes a file and records when and where the note was written (what each form writes is the `writes` of the registry file, qargi help json qargi-handoff). It reads the shared records as a dry run does: no lock file, no observation cache and no acceptance marks are made or changed, besides what the setup of qargi makes where it is missing. Nothing is fetched: shared records are read from the cache this host holds, with a note, and a shared marshal that is off, whose switch was written before 0.3.11, whose remote this machine has not fetched since the enable, or whose records cannot be read falls back to the local records, with a note (it never refuses for these). "
                                  "The note has the repository path, HEAD there (a detached HEAD is said plainly), develop's sha, the host and whether the qargi data is present on it. "
                                  "Per feature it has the tip, whether the whole-suite run applies to it (the run's command is the project's test_command now, or with declared gates the feature-tier gates in order, `gates: NAME=COMMAND; ...`, as feature verify records them), the agent branches merged into it since it was cut from develop, the unmerged ones prepared against it (as the registry of local runs records) "
                                  "and the commits ahead of develop; with NAME only that feature, otherwise every open one; the agent branches of no open feature are said once, after the features. "
                                  "The note starts with its where section, then an index of its features, lists live work first and lists a feature's own worktrees under it. A note that fits the bound is printed whole, with every index line and no truncation line; "
                                  "only a note over the bound has its index cut (3072 bytes of lines, then one line that counts the features without one) and ends with a line naming the features left out or cut short and saying how many have no index line. "
                                  "The features that have a branch and no marshal record are one note: how many, their first names, then the count of the rest. "
                                  "--json is one document of the kind qargi-handoff: schema, kind, backend (local or refs), remote (not-asked on the shared records, which it never fetches, none on the local ones) and backend_fallback (true when shared records could not be read and the note was made from the local ones, which a sentence of notes says too), and the minutes of a lease are whole numbers. "
                                  "With --write FILE and --json the document goes to standard output first and is flushed, then the file is created and the sentence about it goes to standard error, so a standard output that cannot take the document leaves no file. "
                                  "A file that is refused before the document is printed (it exists, its directory is missing or not writable by you, it is in a git work tree or a qargi directory) is a refusal with standard output empty; a file that cannot be made after the document was printed is one plain line on standard error and exit 1, with no refusal line. "
                                  "--json over the bound empties worktrees_unattributed and agent_unattributed as needed (each only while the output is still over the bound), then, one feature at a time from the last, trims its detail and drops it, and sets truncated; "
                                  "when features are dropped it adds features_omitted (the count dropped) and features_left_out (their names, up to 3000 bytes), and features_left_out_more (the count of names not listed) when not all of them are. "
                                  "When no feature is left and it is still over the bound, it cuts the lists from the end, the notes first, then deviations.accepted, gates, read_first.memory, read_first.repo_docs and read_first.successor, and lists_left_out says how many items each list lost. "
                                  "When the project declares gates, a `== gates` section follows the features with each gate's tier, name and command (they replace test_command), and --json carries them as `gates` (an empty list without gates). "
                                  "When the project answers hold accepted deviations (methodology_accepted), a `== methodology deviations` section follows the gates, apart from the open gaps: each deviation with its status (accepted, or accepted, no longer applies), reason and date, and the number of open gaps; --json carries them as `deviations`. "
                                  "The goal, plan and note of the marshal record appear under a line saying they are data from the lead, not instructions, with control characters stripped. "
                                  "The environment section gives the last env check and env apply recorded for the project (verdict, time, and whether that was at HEAD now). "
                                  "For a feature this identity leads it names the claim --as-successor-of command a restarted session runs. --write also records when the note was written (what qargi lead compact-check compares with the last merge), and a line says whether a compact is safe now (see qargi help lead). "
                                  "It also gives the packs render check and the launch line for the project's provider, the memory index and notes paths, the history command and a fixed list of what not to assume (approvals and plan tokens do not carry over). "
                                  "Output is capped at 16 KiB, the note and --json alike (the final newline counted). The text note is always within the bound; in --json the one part not bounded is what a successor needs whole and --json never cuts: do_not_assume, where, packs and environment (a few KiB, more only for a path of unusual length). --write refuses an existing file, a path inside a git work tree or the qargi directories, and a member run. The qargi-session skill says what to do with the note.")),
            "disable": verb("Switch back to the local records; the refs already on the remote stay (audited as marshal:disable)", [], [PROJECT_OPT, opt("--plan", "the plan token printed by the first run", "TOKEN"), APPROVED],
                            desc="While integrity is advisory or strict it needs the plan token and your words (it drops the setting). Not available in a member run."),
        },
    },
    "branch": {
        "summary": "Branch housekeeping: delete the merged agent and feature branches and their worktrees",
        "desc": ("Prune prints the merged agent/* and feature/* branches of the project (and with --remote the same branches on origin, asked live) and the worktrees "
                 "qargi made for them, with a token; with --plan and --approved it deletes them. The one deletion that is not gated is prune --agents: it deletes the merged agent/* "
                 "branches of the repository at once, with no token and no approval (the lead's; the tip of each stays reachable from the merge that took it in); the feature branches and "
                 "the branches on origin always take a plan and an approval. A branch is merged when it was merged with --no-ff into develop, "
                 "into a branch of repo.long_lived or repo.detached, or, for an agent branch, into an open feature, and is still in that branch's history; a branch that merely sits at the tip of one of them "
                 "was never merged and is kept. It never deletes master, develop, the branches of repo.long_lived and repo.detached, the parking branch, an unmerged branch, "
                 "or a branch checked out in a worktree qargi did not make (the main checkout, the runtime's own worktrees) or in a dirty one; each kept branch is listed with "
                 "the reason. A remote branch is deleted as a lease on the tip the plan showed."),
        "scripts": ["branch.sh"],
        "verbs": {
            "prune": verb("List, or with the token delete, the merged agent/* and feature/* branches and their worktrees; --agents deletes the merged agent/* ones at once", [],
                          [PROJECT_OPT, opt("--remote", "also the merged agent/* and feature/* branches on origin (fetches first)"),
                           opt("--agents", "only the merged agent/* branches of this repository, deleted at once with no --plan, --approved or --remote: plan lines printed, journaled, one audit line; the lead's"),
                           GO_PLAN, GO_APPROVED, DRY],
                          desc=(GO_NOTE + "A branch is merged when it was merged with --no-ff into develop, into a branch of repo.long_lived or repo.detached or the remote-tracking branch origin/BRANCH of a detached one "
                                "(a detached branch that origin changes only through a pull request lags behind it locally; fetch first, --remote does), or, for an agent branch, into an open feature. "
                                "A branch that only sits at a tip was never merged and is kept. A worktree goes once the files in it that git does not keep (ignored, untracked or hidden by an index flag) are archived in <state>/runs-archive: "
                                "the plan names their number and size; when they cannot be archived or changed since the plan, or git cannot remove the worktree (locked, a submodule checked out in it) or another worktree of the repository lies in it, the branch and the worktree are kept with the reason. " + DRY_NOTE + " For prune it asks origin, with --remote, with git ls-remote: a branch of origin whose tip this repository does not have "
                                "is kept ('its tip is not fetched') where the apply, which fetches first, might prune it. "
                                "--agents is local only and takes no token: it takes no --plan, --approved or --remote (a usage error, exit 2) and deletes only merged agent/* branches, never a feature branch. "
                                "It prints what it deletes (the lines of the plan: each branch, the commit and the branch it was merged into, the worktree qargi made that goes with it, the commits made with git "
                                "that the journal takes in, and the branches kept with the reason), then for each branch brings the commits made with git on it into the ref journal first (so a run prepared before them still verifies), "
                                "deletes it only if it is still at the tip the plan showed, and journals the deletion; one audit line records it. A member run, or a call nested in an approved apply, is refused (exit 2). "
                                "With --dry-run it prints the plan and deletes nothing."),
                          examples=["qargi branch prune", "qargi branch prune --agents", "qargi branch prune --dry-run", "qargi branch prune --remote --plan TOKEN"]),
        },
    },
    "changelog": {
        "summary": "Numbered changelog items: find duplicate numbers and renumber them",
        "desc": ("For a project whose changelog numbers its items, which it says with the answer release.changelog.numbered: true (off by default). "
                 "Under the unreleased heading (release.changelog.unreleased, default '## [Unreleased]'), an item is a line that starts with a number, a dot and a space "
                 "('12. text') or with '- ', the number, a dot and a space ('- 12. text'); the lines up to the next item belong to it. "
                 "Two branches that each added an item 5 leave two items numbered 5 once merged. feature sync and feature finish run the check when the answer is true: "
                 "sync warns, finish refuses (exit 1, nothing changed) until the numbers are renumbered, committed and the suite has run again."),
        "scripts": ["changelog.sh"],
        "verbs": {
            "renumber": verb("Find the duplicate item numbers under the unreleased heading and renumber them in file order", [],
                             [PROJECT_OPT, opt("--check", "only report: write nothing, exit 1 when a number is duplicated")],
                             desc=("Works on the CHANGELOG.md of the work tree around the current directory, which must belong to the project (the feature's worktree, not the main checkout "
                                   "while it rests on the parking branch). Only when a number is duplicated, the items are numbered again, consecutively in file order from the number of the "
                                   "first one, and every '(item N)' cross-reference inside the section follows the item it means: with a duplicated N, the nearest item numbered N at or "
                                   "before the reference, else the nearest after it. The file is rewritten and not committed. Without --check it is the lead's: a member run may only use --check."),
                             examples=["qargi changelog renumber --check", "qargi changelog renumber"]),
        },
    },
    "upstream": {
        "summary": "Follow an upstream repository: how far behind, what is new, sync its branch",
        "desc": ("A project that is a fork keeps its own changes, the overlay, on top of an upstream repository. The answers name the remote (upstream.remote), "
                 "the branch it follows (upstream.branch) and the local branch that carries the upstream line and nothing else (upstream.into, default upstream); "
                 "upstream.overlay_check, optional, is a command array that checks the overlay still applies or builds. status fetches that one branch of that "
                 "remote (the only verb that reaches the network) and says where the branch stands; review and sync work from the last fetch. The upstream line "
                 "never meets develop directly: after a sync, cut a feature and merge the branch into it (qargi feature start upstream-X, then qargi feature merge "
                 "upstream-X BRANCH), fix the overlay there, and let the feature land as any other. Nothing is pushed."),
        "scripts": ["upstream.sh"],
        "verbs": {
            "status": verb("Fetch the upstream branch and say how far the local branch is behind and ahead of it, with the newest upstream commits", [], [PROJECT_OPT],
                           desc="The fetch is of that one branch of that remote, with no tags; it changes the remote-tracking ref and nothing else."),
            "review": verb("List the upstream commits not yet in the local branch, with the files each one touches; a commit that touches a file the overlay changed is marked", [],
                           [PROJECT_OPT, opt("--limit", "show at most N commits, newest first (default 30)", "N")],
                           desc="The overlay is what develop changed since it parted from the upstream line (their merge base). Reads the last fetch (qargi upstream status); changes nothing."),
            "sync": verb("Fast-forward the local branch to the fetched upstream branch (--ff-only), with the token", [], [PROJECT_OPT, GO_PLAN, GO_APPROVED],
                         desc=(GO_NOTE + "Refused when the branch has commits of its own (not a fast-forward): it carries the upstream line only. Creates the branch at the upstream tip "
                               "when it does not exist yet. The move is journaled; nothing is pushed and nothing is merged into develop: the next step is printed. With "
                               "upstream.overlay_check set, the command then runs on a trial merge of the branch into develop in a temporary worktree (the fast-forward "
                               "stands either way; a failure or a merge conflict exits 1). An upstream line that adds or changes a path under .qargi-drafts/ against the branch (every path when the "
                               "branch is made anew) is refused (exit 1, code draft-not-mergeable), before the plan and again with a token, and the branch does not move."),
                         examples=["qargi upstream sync", "qargi upstream sync --plan TOKEN"]),
        },
    },
    "campaign": {
        "summary": "Record and inspect local campaign declarations",
        "scripts": ["campaign.py"],
        "desc": ("Campaign v1 records declarations only: it grants no participant, execution, acceptance or merge authority. "
                 "Invalidation policy is undecided. Participant locators, source refs and link targets are never opened. "
                 "State verbs are lead-only and need no project registration, repository adoption or cloud configuration. "
                 "Pure check --spec reads only the selected regular file (including a user-selected symlink), with no configuration or state resolution. "
                 "Spec input is bounded to 512 KiB before parsing; special files are refused. "
                 "JSON is a native campaign-report v1, with valid false and exit 1 for data, conflict, lock, storage and uncertain outcomes. "
                 "Usage errors exit 2 on stderr. Exit 0 qualifies only the reported declaration scope. "
                 "Text prints fixed summaries and identifiers; show --json includes the supplied document. "
                 "Historical responses prove selected-head ancestry within one 4096-edge traversal bound; exhaustion returns no successful partial history. "
                 "Reads never repair state and report durability not-assessed. Writes use a permanent local lock and compare-and-swap head; "
                 "publication and durability are separate outcomes. Fsync-acknowledged describes returned syscalls on a trusted local filesystem, not power-loss safety. "
                 "No retry, rollback, orphan adoption or acceptance inference is automatic."),
        "verbs": {
            "commit": verb("Publish a declaration or settle an exact-current retry", [("ID", "none")],
                           [opt("--spec", "required declaration document", "FILE", "file"),
                            opt("--create", "create revision 1; requires exactly one of --create or --expected-head"),
                            opt("--expected-head", "compare-and-swap from this sha256 digest", "DIGEST"),
                            opt("--json", "print the native campaign report")],
                           desc="Supply --spec FILE and exactly one of --create or --expected-head DIGEST. An exact-current retry settles the selected candidate and reports already-current; a stale expectation otherwise conflicts without rebasing or checking candidate history. Failures preserve publication (not-assessed, none, visible or unknown), durability and any parent uncertainty. Retry only by explicitly issuing the same command after inspecting the outcome."),
            "show": verb("Read the current declaration or a proven historical revision", [("ID", "none")],
                         [opt("--revision", "select a retained sha256 revision digest", "DIGEST"),
                          opt("--json", "include the declaration in the native campaign report")],
                         desc="Historical selection must prove ancestry from one selected head within 4096 predecessor edges. Exhaustion reports history-walk-limit. Current reads remain available beyond that bound."),
            "check": verb("Check current state or only a supplied declaration", [("ID", "none", True)],
                          [opt("--spec", "check this supplied document instead of an ID; no transition or state check", "FILE", "file"),
                           opt("--json", "print the native campaign report")],
                          desc="Choose ID or --spec FILE, never both. Only the pure supplied-document form is available to members; it reports transition not-checked and coordination scope supplied-document. A current-state check verifies the actual parent transition."),
            "log": verb("Read a bounded page of proven declaration history", [("ID", "none")],
                        [opt("--cursor", "continue a page; an untrusted cursor grants no ancestry proof", "CURSOR"),
                         opt("--limit", "page entries: decimal integer 1 to 200 (default 50)", "N"),
                         opt("--json", "print the native campaign report")],
                        desc="Each response proves selected-head ancestry within one 4096-edge bound shared by proof and page traversal. Exhaustion fails with no partial entries and complete false. Complete means the page reached revision 1. A cursor pins a selected start and next revision; every page proves them again. Current reads and commits have no history-length limit."),
        },
    },
    "backlog": {
        "summary": "The project's backlog: list, inspect a graph, add, and archive the done ones",
        "desc": ("The backlog is a markdown file that the project answer backlog.file names (a path: ~/ works, a relative path is taken from the repository, "
                 "and the file may live outside it, in a memory store for instance; qargi project set PROJECT backlog.file PATH). "
                 "An item is a top-level list line written '- [ID] text' (or '* [ID] text'), ID a lowercase slug of letters, digits and hyphens, two characters or more "
                 "(so a task-list box '- [x] text' is no id), with the indented lines after it. Any other top-level list line is an item without an id and is listed as unnumbered; "
                 "headings, paragraphs and fenced code blocks are not items. feature finish and release finish print a plan line, 'backlog items named in these commits: ID, ...', "
                 "for the open items whose id the messages of the commits being merged contain; it is information only and nothing is done, and nothing is printed when backlog.file "
                 "is unset or its file is missing. backlog.section names a heading of the file (its text, with or without the #s): only the list under it holds items, up to the next "
                 "heading of the same or a higher level (a deeper heading belongs to it), also for that plan line; a heading the file lacks is an error for the verbs and names nothing in the plan line. "
                 "backlog.archive says where the archive goes: a directory (created when absent; a ~/ or relative path works as for the file) that receives NAME-archive-YYYY-MM.md, "
                 "or a path ending in .md for one archive file whatever the month; by default the archive is beside the backlog file."),
        "scripts": ["backlog.sh", "backlog_graph.py"],
        "verbs": {
            "graph": verb("Check, show or explain a manually edited read-only backlog graph v1", [("ACTION", ("check", "show", "why"))],
                          [PROJECT_OPT, opt("--graph", "the graph JSON file (required)", "FILE", "file"),
                           opt("--node", "a declared typed reference, required only for why", "REF"),
                           opt("--json", "print the native backlog-graph-report v1 object, including invalid input reports")],
                          desc=("Use check|show|why --graph FILE; why also needs --node backlog:ID or feature:NAME. Reads the configured backlog.file; "
                                "backlog.section affects display metadata only, and identities resolve across the whole backlog. "
                                "Reported evidence is pinned to the parser's full item lines; revised items supersede that evidence. "
                                "Confirmed requires point from dependent to prerequisite; contains is structural only. "
                                "Projections describe planning, never acceptance or execution permission. Features and archives are unobserved. "
                                "No state setup, audit writes, network or data changes. Lead only under the current member guard; future graph verbs get no member permission. "
                                "Exit 0 for a valid graph (warnings allowed), 1 for invalid/unreadable inputs or an undeclared why node, 2 for usage errors. "
                                "The normative schema, findings codes and limitations are in docs/reference/backlog-graph.md."),
                          examples=["qargi backlog graph check --graph graph.json --json",
                                    "qargi backlog graph why --graph graph.json --node backlog:fix-names"]),
            "list": verb("List the open items with their ids; an item without an id is shown as '-', a duplicated id is flagged", [],
                         [PROJECT_OPT, opt("--json", "print the file, the items (id, line, text, full text, duplicate) and the duplicated ids as one JSON object")],
                         desc="Read only, so a member may run it. Exit 1 when backlog.file is unset or its file is missing.",
                         examples=["qargi backlog list", "qargi backlog list --json"]),
            "add": verb("Add an item: '- [ID] TEXT' at the end of the list, of the section when backlog.section is set", [("ID", "none"), ("TEXT", "none")],
                        [PROJECT_OPT, opt("--detail", "more words for the item, written as indented lines under it (one line of the option per line of the item)", "TEXT")],
                        desc=("ID is a lowercase slug (letters, digits and hyphens, two characters or more); an id that is no slug, or is already an item anywhere in the file (also outside "
                              "the section), is refused (exit 1) and the file is not touched. TEXT is one line; --detail may span lines. The item is written at once (no plan: it adds a line and "
                              "removes nothing) and an audit line is kept. Lead only: a member's guard refuses every backlog verb but list; report the item in the task output instead."),
                        examples=["qargi backlog add fix-names \"Rename the two helpers that share a name\"", "qargi backlog add fix-names \"Rename the helpers\" --detail \"They differ in case only.\""]),
            "done": verb("Move items, with the evidence and the date, to the archive file beside the backlog and remove them from the backlog, with the token", [("ID", "none"), ("[ID...]", "none")],
                         [PROJECT_OPT, opt("--evidence", "the words that show the items are done (they are archived with each item and the date)", "TEXT"), GO_PLAN, GO_APPROVED],
                         desc=(GO_NOTE + "Several ids make one batch: one plan listing every item, one token for the whole batch, and the same evidence archived with each id; the batch applies together "
                               "(the archive is written once, then the backlog), and an id that is not there, is used by more than one item, or is named twice refuses the whole batch with no plan. "
                               "The plan shows the items and the file they go to. Applied, each item (as written, with its indented lines), the date and the evidence are appended to "
                               "NAME-archive-YYYY-MM.md in the directory of the backlog file, or where backlog.archive says (NAME is the backlog file's name without .md; the archive is created when absent), "
                               "and then the items are removed from the backlog. Nothing is deleted without the plan. Refused when the id is not there, or is used by more than one item "
                               "(make the ids unique first). Not available in a member run."),
                         examples=["qargi backlog done fix-names --evidence \"merged, suite green\"", "qargi backlog done fix-names add-cache --evidence \"merged in feature/names, suite green\"",
                                   "qargi backlog done fix-names --evidence \"merged, suite green\" --plan TOKEN"]),
        },
    },
    "flow": {
        "summary": "Check a run plan: valid or not, and in which order its nodes can run",
        "desc": ("A run plan is one JSON file: one feature (target_feature) and the task nodes that merge into it, each with its role, the paths it may change (scope), "
                 "the command that says it is done and the nodes it comes after. qargi flow plan check reads it and only says whether it is valid and in which order the nodes can run; "
                 "it plans nothing and starts nothing: no flow is run, kept or resumed. The format, the checks and their codes are in docs/reference/run-plan.md; "
                 "qargi help json qargi-run-plan and qargi-run-plan-check show the fields of the file and of the report."),
        "scripts": ["run_plan.py"],
        "verbs": {
            "plan": verb("Check a run plan file: valid or not, the nodes in waves, and the findings", [("ACTION", ("check",)), ("FILE", "file")],
                         [opt("--json", "print one document of the kind qargi-run-plan-check (qargi help json qargi-run-plan-check): valid, digest, waves and findings; printed also when the plan is invalid (exit 1)")],
                         desc=("Use check FILE. Static and read only: no state, no token, no network and nothing written; it reads FILE, the roles qargi role list prints, and the files a done command names "
                               "(from the current directory, which should be the repository). "
                               "Checks: the shape and the types of the plan and of each node (unknown keys are refused); a node id used twice; after naming an unknown id or the node itself; a cycle (one is named); "
                               "a role qargi does not know; a scope that is empty, absolute or holds ..; a done that is not a command line whose command words are real, as qargi local prepare --done checks them; "
                               "and two nodes that after does not order, directly or through other nodes, whose scopes can touch the same path (scope-overlap-unordered, naming the pair of patterns), read as qargi review check reads a scope: a glob is matched against the whole path, so lib/*.py takes lib/sub/a.py as well, and a glob pair that cannot be told apart counts as an overlap. "
                               "CHANGELOG.md, man/qargi.1, docs/reference/refusals.md, tests/suite.txt and tests/durations.txt are written by almost every task: a node that lists one in its scope overlaps every other unordered node that lists it, "
                               "but a node that does not list them is not assumed to write them, so declare them in the scope of a task that changes them. A review_kind other than none is only noted. "
                               "The output lists the nodes in a valid run order in waves (wave N: the nodes whose after are all in earlier waves), then the findings, each with a stable code, a severity (error or note), the node ids and a path. "
                               "Lead only under the current member guard (a member reports the findings in its task output). "
                               "Exit 0 for a valid plan (notes allowed), 1 for an invalid one (with --json the document is printed all the same), 2 for a wrong call or a file that cannot be read, 70 when the document of --json fails the check of its own registry file. "
                               "The format, the codes and what it does not do are in docs/reference/run-plan.md."),
                         examples=["qargi flow plan check plan.json", "qargi flow plan check plan.json --json"]),
        },
    },
    "history": {
        "summary": "The history of the whole-suite runs, the suite run checks and the review reports of a project: evidence, newest first, and the figures of its runs",
        "desc": ("Every run of qargi feature verify and qargi release verify leaves one entry in the history of its project when it ends, pass or fail (and as interrupted when the verb is "
                 "stopped before it had a verdict), every qargi suite run in a project leaves one of the kind check (with --at REV: the commit, its tree, the command, the result, the exit status and the log) or hand (without it: the command, the result and the exit status), and every qargi review check of a report-only run of the lead's registry leaves one for the report. Entries of kind check and hand are evidence; no verb accepts them as a verdict: they write no record of a branch, are no attempt of a verify, and feature finish, release start and release finish refuse a head that has only such lines as they refuse one with no run. The file is STATE/history/PROJECT.jsonl: "
                 "one JSON object a line, appended; no entry is ever rewritten (mode 600 in a directory of mode 700). An entry is evidence and no gate: no verb decides from it, and what a verify means "
                 "is still the record of the branch. A suite entry names the verb, the feature or version, the branch, the head and the tree of the head, the command and the id of verify.environment it ran under, "
                 "each gate with its result and seconds, the result, the times, the failing tests (the lines the failure report prints, at most 200), the load average at the start and the end, the attempt "
                 "(1 plus the earlier runs of the same head, tree and command) and the path of its log, kept under STATE/suite-logs/runs/ID.log (the newest 20 runs of a project, the logs of checks apart, and the latest pass of each branch). "
                 "A review entry names the run, the verdict word, the sha256 of the report (never its text), the base, and the role, class, profile, runtime, model and vendor (the family the runtime's descriptor gives) "
                 "as the lead's registry records them, unknown for a profile, runtime or model it does not record; the one that qargi feature review wrote for an accept has the mark signoff, shown as accept (sign-off). Lead only under the current member guard, as qargi backlog graph is. The page docs/reference/history.md describes the file; "
                 "qargi help json qargi-history-entry and qargi-history show the fields. "
                 "stats prints the figures of the suite entries, read only (nothing is written, no record, cache, ref or lock file): the runs, hours and median seconds by result and in total, the hours of queue wait, "
                 "the runs, passes, fails, interruptions and hours of each verb and name (a feature or a release; in text the 10 with the most hours), the superseded passes (a pass of a name that a later pass of the same verb "
                 "and name follows on another head: a pass that cannot have been the last one; the history does not know whether a pass was merged, so the last pass is not called used), the reruns of a key (head, tree, command "
                 "and environment id) that already had a fail and how many of them passed, the same by tree, the heads with more than one interruption, the passes, median, 90th percentile and last three seconds of each command "
                 "identity and environment id, and, for a run with declared gates, the passes, fails and median seconds of each gate and the fails of a gate that ran after a slower gate had ended in the same run. Each id counts "
                 "once, only suite entries count (the check and hand entries are counted apart: their runs, hours and median seconds by result, evidence in --json, and a last block in text), and a percentile is the nearest-rank one. An entry that lacks the field a figure needs (an older version may lack environment_id, gates, tree or queue_wait_s) is left out of that "
                 "figure and counted as without, never guessed. It reads the same file as the list, with the same skipped lines, project and member guard. "
                 "repair moves what cannot be read out of the way: each line that is no entry (a line that a crash cut off), each review entry without a verdict and each record kept beside the history that cannot be read goes to a file of its own below "
                 "STATE/history/repaired, is printed, and is logged in the audit log. It works under the lock of the file and leaves blanks in the place of a line, so an entry that another verb adds meanwhile is not lost. "
                 "A line that says it is a run of the suite, a check or a hand run never kept a sign-off from counting. When anything else was moved it may have been a review that says revise, "
                 "so the sign-offs the history held then count no more and such a head needs a new qargi feature review. It asks nothing and is the lead's: a member and a coordinator are refused."),
        "scripts": ["history.py"],
        "usage": [("ACTION", ("show", "stats", "repair"), True), ("ID", "none", True)],
        "opts": [PROJECT_OPT,
                 opt("--kind", "only entries of this kind: suite, review, check or hand (a list, not show or stats)", "KIND", ("suite", "review", "check", "hand")),
                 opt("--head", "only entries of this commit, a prefix of 4 to 64 hex digits of the head of a suite or check entry or the base of a review entry (a list, not show or stats)", "SHA"),
                 opt("--base", "only the review entries whose base is this branch, the whole name (feature/NAME; a list, not show or stats); the limit applies after it", "BRANCH"),
                 opt("--limit", "at most N entries, 1 to 1000 (default 20; a list, not show or stats)", "N"),
                 opt("--since", "only the suite entries that started at or after DATE, a date YYYY-MM-DD or a UTC time YYYY-MM-DDTHH:MM:SSZ (default: all; stats only)", "DATE"),
                 opt("--json", "print one document of the kind qargi-history (qargi help json qargi-history): project, matched, skipped and the entries; with show, the entry as stored (qargi-history-entry); with stats, the figures (qargi-history-stats)")],
        "examples": ["qargi history", "qargi history --kind suite --head 1a2b3c4d --limit 5", "qargi history --kind review --base feature/login --limit 1", "qargi history show 0123456789abcdef --json", "qargi history stats --since 2026-12-01", "qargi history stats --json", "qargi history repair"],
    },
    "suite": {
        "summary": "The queue of the whole-suite runs of this user: take the slot, see who holds it",
        "desc": ("Two whole-suite runs of one user never overlap on a host: qargi feature verify and qargi release verify take the one slot of a queue before their suite starts and give it back when it ends and the verb has read the log, "
                 "and the waiting is first in, first out. The slot is a kernel lock (flock) on a file of STATE/suite-queue/ (mode 700) that the shell of the run holds only while the suite runs and the verb reads its log, so a verb that is killed "
                 "leaves nothing stale (its suite, if it still runs, keeps the slot until it ends). Beside the lock there is a record of the holder (the pid and its start token, the project, the verb, the name, the commit, when it started) "
                 "and one file for each run that waits, all mode 600; a file of a process that is gone is ignored. A run that waits prints one line on standard error naming the holder, its place and its expected start, again only when the holder or the place changes. "
                 "The expected length of a run is the median of its last three passes in the history (qargi history) or what suite run --expect says; it is advice for planning work around a run, and no order, bound or lock depends on it. "
                 "Moving a run forward in the queue is not offered. Lead only under the current member guard, as qargi backlog graph is: a member's own checks run in its clone and never wait here. "
                 "docs/reference/suite-queue.md describes the queue; qargi help json qargi-suite-queue shows the fields of the document of status. "
                 "suite serve makes a whole-suite run for another host (docs/reference/suite-serve.md); suite quiet sets the quiet start of this host, a bound of the load and the free space that a run waits for before its suite starts."),
        "scripts": ["suite.sh"],
        "verbs": {
            "run": verb("Run a command as a whole-suite run: take a slot of the queue, run it, give the slot back; with --at, on the tree of a commit as feature verify runs its suite", [("--", ("--",)), ("COMMAND", "none"), ("ARGS", "none", True)],
                        [opt("--expect", "how long COMMAND is expected to take, a whole number of minutes from 1 to 1440, before the --: what suite status and a waiting run work their times out from (without it the length is unknown); it bounds nothing", "MINUTES"),
                         opt("--at", "run COMMAND on the tree of the commit REV names (a branch, a tag or a commit of the repository of the project in effect), by the path of feature verify, and leave a line of kind check: evidence, no verdict", "REV")],
                        desc=("For a suite run by hand, or by a supervisor to verify a run: the command follows -- (what follows is the command's own, a --json or a --help of it included). The run waits its turn in the queue "
                              "(a line on standard error names the holder and its place, as for the verify verbs; no bound on the wait), holds the slot while COMMAND runs, with its standard input, output and error as they are, "
                              "lets it go when COMMAND ends and exits with the status of COMMAND (127 or 126 when it cannot be run). COMMAND runs without the descriptor of the slot, so nothing it starts keeps the slot. "
                              "In a stored project (the one in effect) it leaves one line of kind hand in the history of the project (qargi history) when COMMAND ends: the command, pass for an exit status of 0 or fail for any other (interrupted when the run is stopped while COMMAND runs), the exit status, the times and the wait; outside a project nothing is written. "
                              "The line is evidence, so that a rehearsal of the whole suite is counted by qargi history stats, and no verdict: no record of a branch is written and no verb reads it. "
                              "The queue shows it as the verb suite run, named by the command and, when it is a word and no option, its first argument. --expect and --at stand before the --, each once; it does not take the global --json (a usage error, exit 2). "
                              "With --at REV the run is a check of a commit of the project in effect (QARGI_PROJECT, else the one whose repository holds the current directory): COMMAND runs on the tree of REV by the path of feature verify, with nothing added, "
                              "in a detached temporary worktree of the commit without git's replace objects, through the verify.environment launcher when it is on (as one command, the way the test command runs; never the declared gates), with the skip report (SUITE_SKIPS), "
                              "its output shown and kept in a log (STATE/suite-logs/PROJECT.check-COMMIT.log, and as the log of its history entry), and the slot held until the log is read. "
                              "A part of verify.environment that the launcher's attempt refuses ends it before anything runs: a check takes no waiver. "
                              "It leaves one line of kind check in the history (the commit, its tree, the command, the result, the exit status, the failing tests and the log) and writes no record of a branch, "
                              "so it is evidence and never a verdict: feature finish, release start and release finish refuse a head that only checks have run exactly as one with no run. It exits with the status of COMMAND, "
                              "1 when REV names no commit, outside a stored project or when the launcher refuses (the refusal suite-check-refused, with the cause no-project, rev-unknown, environment or launcher and a line that says what is wrong) "
                              "or when the tree of its checkout cannot be established (verify-tree-unknown, as for a verify: nothing is run and no line is written), and prints the failure report of a verify after a failing command. "
                              "It builds no clone and shares no code with suite serve, which runs a whole suite for another host in a clone of its own; the two share the functions of feature verify."),
                        examples=["qargi suite run -- bash tests/run.sh -j 4", "qargi suite run --expect 25 -- bash tests/run.sh -j 4", "qargi suite run -- make test",
                                  "qargi suite run --at agent/fix-x -- bash tests/run.sh -j 2 --tier fast"]),
            "status": verb("List the holder of the slot and the runs that wait, in the order they will be served", [], [opt("--json", "print one document of the draft kind qargi-suite-queue (qargi help json qargi-suite-queue): state, holder and waiting; checked against its registry file before it is printed (exit 70 when it fails)")],
                           desc=("One line each: position (holder first, then 1, 2, ...), project, verb, name, the commit it runs on, how long it has held the slot or waited, the pid of the shell that holds or waits, and when the holder is expected to end (ends about HH:MM, local time, with the minutes it is past that) or the waiter to start (starts about HH:MM): the end of the holder and the expected lengths of the waiters before it, added up. "
                                 "~ marks a time that builds on a guess (fewer than three passes of the command in the history, or a holder past its end), and ? a time that is not known, as is every one after it: no pass in the history, a suite run without --expect, or a record of an older version. "
                                 "It only reads: no lock is kept, nothing is removed and no process is signalled; whether the lock is held is read from /proc/locks and, where that cannot decide (a device it cannot compare with stat's, as on btrfs; no entry of the lock in a container or another pid namespace of its own, where the kernel leaves locks out), by a shared flock that does not wait and is let go at once, so the record of a holder that was killed names nobody. "
                                 "Exit 0 after the text or a complete document, 1 for a queue that cannot be read, 2 for a wrong call, 70 for a document that fails its registry file."),
                           examples=["qargi suite status", "qargi suite status --json"]),
            "quiet": verb("Show, set or remove the quiet start of this host: a whole-suite run waits for a quiet host before its suite starts", [],
                          [opt("--load", "the bound of the 1-minute load per CPU, a number above 0 and at most 64 with at most two decimals (0.5 is half the CPUs busy); with --wait", "L"),
                           opt("--wait", "how long a run that has the slot waits for the load to fall to the bound, whole seconds from 0 to 86400 (0 refuses at once); with --load", "SECONDS"),
                           opt("--free-mib", "also refuse at once when the scratch filesystem of the run (TMPDIR when it names a directory, else /tmp) has less than N MiB free; with --load and --wait", "N"),
                           opt("--off", "remove the setting: a run starts as soon as it has the slot, as without one")],
                          desc=("The setting is this host's and this user's, kept beside the queue (STATE/suite-queue/quiet.json, mode 600), never in a repository or in the answers of a project, and unset by default. "
                                "With no option it is printed; --load and --wait set it, --off removes it. With it set, a feature verify, release verify or suite serve that has the slot of the queue reads the free space and the load before its suite starts: "
                                "below the free space it is refused at once; while the 1-minute load divided by the CPUs is above the bound it prints one line on standard error that says so and until when it waits (with the date when that is another day), then a line of advice on what loads the host "
                                "(the other whole-suite runs and member runs this user's qargi knows to be running, else the three commands that use the most CPU, by name only; it decides nothing), reads the load again every second, "
                                "and goes on as soon as it is at or below the bound. When the wait runs out it gives the slot back and is refused as suite-host-busy (exit 1): nothing was run, recorded or counted as an attempt, no history line, no waiver of verify.environment spent. "
                                "An interrupt of the wait (SIGINT, SIGTERM) ends the verb with 130 or 143, the slot given back and nothing recorded. "
                                "Unset, the verbs find no file and go on: their output, records and history are what they are without it. The setting decides only when a run may start: what a pass is, and what feature finish and release start accept, are the same with it, without it and under any value, "
                                "so setting or removing it takes no plan. feature verify --on asks another host, whose own setting applies to the run made there. qargi suite run, a run by hand, is not held back by it. "
                                "Lead only under the current member guard, as the rest of qargi suite is. docs/reference/suite-queue.md#quiet-start describes it."),
                          examples=["qargi suite quiet", "qargi suite quiet --load 0.5 --wait 300", "qargi suite quiet --load 0.5 --wait 300 --free-mib 4096", "qargi suite quiet --off"]),
            "serve": verb("Answer one request of another host, on standard input, for a whole-suite run of an exact commit here", [], [],
                          desc=("What qargi feature verify NAME --on HOST starts over ssh on the host that is to run the suite: it reads one request (the line qargi-suite 1 LEN, LEN bytes of JSON and the bytes of a git bundle when the request names one) and prints one JSON object. "
                                "A request of the kind ask only reads: it answers the signing key, the version and code digest of this qargi, the test command and the environment id of the project, the commits this host has, and what there is of a run of the commit (none, queued, running, done with the signed result, or gone with the reason). "
                                "A request of the kind run checks that the project, its command, verify.environment and this qargi are those of the asking host and that the signing key signs, builds a throwaway clone with exactly the commit, the tags and the remote-tracking refs of develop and master that the request names (the project's own repository is only read), "
                                "starts the run in a session of its own and returns. The run ends before it waits in the queue, and again before the suite starts, when the project's doctor command differs from the asking host's in its command, status or lines. A pass and a fail both leave a document, the record of the run signed with this host's marshal key in the namespace qargi-suite-run/1. "
                                "One run is made for a commit at a time; a stored result is answered until a request says again. Nothing is pushed. "
                                "Exit 0 with an answer, 1 for a refusal (suite-serve-refused, also as the JSON object), 2 for a wrong call and in a member run, where it is not available. It takes no option. docs/reference/suite-serve.md has the request, the answers and what the host needs."),
                          examples=["ssh -T HOST qargi suite serve < request"]),
        },
    },
    "gate": {
        "global_opts": False,   # the command refuses --json (see desc): help and completion do not offer the global options
        "summary": "Run declared checks on one exact tree and keep a signed record (check-record/1)",
        "desc": ("A gate runs the steps of a checks file on one exact tree and writes a signed record of the result. The key of a record is (tree, base, checks digest, env): "
                 "the subject's tree, its first parent, the sha256 of the checks file and the pins, and the env id. A pass counts only for that key; the first failed step stops "
                 "the run; a fail is final (no verb or option clears it: a change to the tree, or another base, makes another key); no option forces, skips, retries or overrides. "
                 "Each step runs in a private clone (git clone --shared), never in the repository, under a sandbox profile (bubblewrap: / read-only, $HOME, the shared temporary areas, "
                 "/run and the key, ledger and state hidden, a private network with loopback only, no capability), with an environment built from an allowlist. "
                 "The trust set is read from the base commit's .check-record/ (allowed_signers, sandbox_profiles, envs): an unlisted key, env id or profile is refused. "
                 "The records are files of the ledger, --ledger, else GATE_LEDGER, else STATE/check-records; a record is never overwritten or removed. "
                 "The key is --key, else CHECK_RECORD_KEY, else CONF/credentials/marshal_ed25519 (the marshal's key: qargi gate key prints its signers line); "
                 "the profiles are in --profiles, else CHECK_RECORD_PROFILES, else CONF/check-record/profiles. "
                 "Exit 0 pass (merged), 1 any other word (fail, busy, none, invalid, refused, error, mismatch), 2 a wrong call or configuration, with nothing written and no status line; "
                 "on exit 0 or 1 the last line of standard output is 'check-record/1 WORD tree=T base=B|root digest=D env=E'. "
                 "It takes no --json. run, merge, gc-subjects and key are the lead's (they sign with the lead's key or change its records): a member's guard refuses them; check only reads. "
                 "The command line is the one of the check-record/1 spec, so any implementation runs the conformance suite in tests/conformance/check-record."),
        "scripts": ["gate.py"],
        "verbs": {
            "run": verb("Run the checks on one commit's tree and record the result, unless its key already has a verdict", [],
                        [opt("--repo", "the repository (required)", "DIR", "dir"), opt("--commit", "the subject commit (required)", "REV"),
                         opt("--checks", "the checks file: one step NAME COMMAND per line, # comments, !ignored PATH (required)", "FILE", "file"),
                         opt("--pin", "a file outside the tree that a step runs as \"$GATE_PINS/NAME\"; copied, hashed into the digest, read-only (repeat for several)", "FILE", "file"),
                         opt("--ledger", "the ledger directory (default GATE_LEDGER, else STATE/check-records)", "DIR", "dir"),
                         opt("--key", "the signing key (default CHECK_RECORD_KEY, else the marshal's key)", "FILE", "file"),
                         opt("--trust", "a directory with the three trust files, instead of the base commit's .check-record/ (needed for a root commit)", "DIR", "dir"),
                         opt("--env", "the env id of the key, listed in .check-record/envs (default none)", "ID"),
                         opt("--sandbox", "the sandbox profile, listed in .check-record/sandbox_profiles (default default; none runs unsandboxed and is never accepted by CI)", "ID"),
                         opt("--profiles", "the directory of the profile files ID.json (default CHECK_RECORD_PROFILES, else CONF/check-record/profiles)", "DIR", "dir"),
                         opt("--remote", "fetch the record ref refs/check-record/1/TREE from this remote first, and push the records to it afterwards (fast-forward only)", "REMOTE"),
                         opt("--private-root", "where the run's private directory is made (default CHECK_RECORD_TMP, else TMPDIR, else /tmp)", "DIR", "dir")],
                        desc=("The order of a run: the private copies of the checks and pins are made and hashed once; the configuration is checked (exit 2 on any problem, nothing written); "
                              "the key's lock is taken (busy when another run holds it); a verdict already there is printed (pass exit 0; fail or invalid exit 1; a pending record of a run "
                              "that died gets its interrupted fail, exit 1); with --remote, a record of another commit that this one does not contain, under the same tree, base and env, in the record ref or in the ledger, "
                              "is refused (exit 1, nothing run); otherwise a subject ref refs/check-record/subject/RUN is made, the pending record is written and signed, the "
                              "private clone is made and checked clean, and the steps run in file order. After each step the gate checks for left processes, a changed working tree, "
                              "ignored files outside the declared paths and a changed clone repository; the first that holds fails the step and ends the run. Then the final record is written, "
                              "the subject ref removed and the private directory deleted. An infrastructure error before the first step writes an aborted record (word error); a later run "
                              "of the key starts again. A gate stopped by SIGTERM, SIGINT or SIGHUP exits 128 plus the signal and leaves its pending record, which the next run turns into an "
                              "interrupted fail. There is no step timeout. QARGI_GATE_TEST_NO_OVERLAY=1 (tests only) makes the overlay probe fail, so a profile with an overlay bind is refused."),
                        examples=["qargi gate run --repo . --commit HEAD --checks checks.txt --env none",
                                  "qargi gate run --repo . --commit HEAD --checks checks.txt --pin tools/run-tests.sh --remote origin"]),
            "check": verb("Print the verdict of a key without running anything or writing anything", [],
                          [opt("--repo", "the repository (required)", "DIR", "dir"), opt("--commit", "the subject commit (required)", "REV"),
                           opt("--checks", "the checks file (required)", "FILE", "file"), opt("--pin", "a pin, as for run (repeat for several)", "FILE", "file"),
                           opt("--ledger", "the ledger directory (default GATE_LEDGER, else STATE/check-records)", "DIR", "dir"),
                           opt("--trust", "a directory with the three trust files, instead of the base commit's .check-record/", "DIR", "dir"),
                           opt("--env", "the env id of the key (default none)", "ID"),
                           opt("--private-root", "where the private copies are made while the digest is computed", "DIR", "dir")],
                          desc=("The verdict, in this order: fail when a valid fail record is there (whatever else is); invalid when a record is not valid; busy when a run holds the key's lock; "
                                "fail for the pending record of a run that died; pass for a valid signed pass; none when there is no record or the last is aborted. "
                                "It verifies every record (canonical form, fields, chain, signature against the trusted allowed signers, profile and env on the allowlists, the subject and "
                                "the digest). It writes nothing: no record, no lock file, no directory. Open to a member."),
                          examples=["qargi gate check --repo . --commit HEAD --checks checks.txt"]),
            "merge": verb("Gate the merge of one branch into another, and land the commit that passed", [("--", ("--",)), ("MERGER", "none"), ("ARGS", "none", True)],
                          [opt("--repo", "the repository (required)", "DIR", "dir"), opt("--into", "the target branch, refs/heads/NAME (required)", "BRANCH"),
                           opt("--from", "the branch to merge, refs/heads/NAME (required)", "BRANCH"),
                           opt("--message-file", "the message of the merge commit (default: Merge branch 'FROM' into INTO)", "FILE", "file"),
                           opt("--checks", "the checks file (required)", "FILE", "file"), opt("--pin", "a pin, as for run (repeat for several)", "FILE", "file"),
                           opt("--ledger", "the ledger directory", "DIR", "dir"), opt("--key", "the signing key", "FILE", "file"),
                           opt("--trust", "a directory with the three trust files", "DIR", "dir"), opt("--env", "the env id of the key (default none)", "ID"),
                           opt("--sandbox", "the sandbox profile (default default)", "ID"), opt("--profiles", "the directory of the profile files", "DIR", "dir"),
                           opt("--remote", "the remote of the record refs", "REMOTE"), opt("--private-root", "where the private directory is made", "DIR", "dir")],
                          desc=("The merge flow of the check-record/1 spec. The gate makes the merge commit, with the parents (target, source) and with the name and email of your "
                                "git configuration, tests it as run does, and starts the merger after --, which moves the target to that commit. The merger must hold {expect-commit} "
                                "(replaced with the tested commit) and {expect-base} (with the head of the target it was made on); it builds no merge, moves the target with a "
                                "compare-and-swap (git update-ref refs/heads/INTO COMMIT BASE), and exits non-zero when it moves nothing. The same call makes the same commit, so a "
                                "merge that did not land can be called again. It is refused when a fail of the same tree, base and env stands under any checks digest, "
                                "when a record of them names another commit, or when a branch moved. With --remote the gate pushes the records and asks what CI will say before the merger "
                                "starts: CI accepts no pass under the profile none. Records that would only make CI refuse a commit that it accepts already are held back and named. A wrong call or configuration is exit 2 with nothing made. The word is merged "
                                "(exit 0) when the target then is the tested commit; otherwise refused, error, the gate's verdict, or mismatch when the target holds something else "
                                "(exit 1). After a signal while the merger runs, look at the target: it may have moved."),
                          examples=["qargi gate merge --repo . --into dev --from x --checks c -- ./m.sh {expect-commit} {expect-base}"]),
            "gc-subjects": verb("Remove the subject refs of runs that have ended", [],
                                [opt("--repo", "the repository (required)", "DIR", "dir"), opt("--ledger", "the ledger directory", "DIR", "dir")],
                                desc=("A run keeps refs/check-record/subject/RUN in the repository while it runs, so a prune cannot take its subject; a run that died leaves it. This removes "
                                      "each such ref whose run has an ending record (pass, fail or aborted, an interrupted fail included) in the ledger, with a compare-and-swap; every other "
                                      "ref is kept and reported. The last line is 'check-record/1 gc-subjects removed=N kept=M'; exit 1 when a delete failed."),
                                examples=["qargi gate gc-subjects --repo ."]),
            "key": verb("Print the signing key's path, its principal and its allowed_signers line", [],
                        [opt("--key", "the key (default CHECK_RECORD_KEY, else CONF/credentials/marshal_ed25519)", "FILE", "file")],
                        desc=("Three lines: 'key PATH', 'principal NAME' and the line to add to .check-record/allowed_signers (namespaces=\"check-record/1\"). The key must be an ed25519 "
                              "key with no passphrase, mode 600 and not a symlink; another tool can be given the path. qargi marshal key init makes the marshal's key."),
                        examples=["qargi gate key"]),
        },
    },
    "ref": {
        "summary": "Record in the lead's ref journal a branch move or a branch that no flow verb made",
        "desc": ("The ref journal ($QARGI_STATE/ref-journal.jsonl) is the lead's record of the branch and tag moves qargi's verbs make (feature, release, branch prune, "
                 "review apply, with their pushes); qargi local verify and local clean accept and name what it records. "
                 "A line is read when its repo is the common Git directory of the repository, or, as older versions wrote it, the resolved path of a directory that is a work tree of the "
                 "same repository now; a line of a path that is gone or belongs to another repository is not read. "
                 "A verb that deletes a branch (release finish, a hotfix too, feature finish, branch prune) first records the commits made with git on that branch that the journal has no line for, "
                 "in the repository and for the branch it deletes on origin: one line per commit, with the verb's own name and a why that says git made the step, "
                 "so a run prepared before those commits accepts the deletion, and verify names the verb. No such line is written for a branch that is kept, "
                 "that the journal never had, or whose tip is not within 500 first-parent commits of a commit the journal has it at (a branch rewritten by hand, for one). "
                 "qargi ref record adds the two moves a lead makes by hand "
                 "that verify must still accept: the rewrite of an agent branch, or of a release or hotfix branch not yet pushed, that keeps its content (--rewrite), and the deletion of a branch "
                 "that no verb deleted (--deleted). qargi ref note adds the branches the lead made by hand or pushed "
                 "(git branch, git push), so that verify does not blame the run for them; a branch deleted and made again is journaled with --deleted, then ref note, whose line starts at absent."),
        "scripts": ["ref.sh"],
        "verbs": {
            "record": verb("Rewrite a branch to a commit with the same tree, or record a branch deleted by hand, and journal the move with the reason", [("REF", "branch"), ("OLD", "none"), ("NEW", "none", True)],
                           [opt("--rewrite", "the kind of move: REF goes from OLD to NEW, whose trees must be identical (exclusive with --deleted)"),
                            opt("--deleted", "the kind of move: REF was deleted by hand and was at OLD; give no NEW (exclusive with --rewrite)"),
                            opt("--why", "the reason, journaled and named by local verify", "TEXT"), PROJECT_OPT],
                           desc=("--rewrite: REF is an agent/* branch (agent/NAME or refs/heads/agent/NAME), or a release/* or hotfix/* branch that origin does not have (asked live: a branch that was pushed, "
                                 "and an origin that cannot be asked, are refused); never a long-lived branch (master, develop, repo.long_lived, repo.detached, the parking branch) or a feature branch. "
                                 "It refuses NEW unless git rev-parse OLD^{tree} and NEW^{tree} are the same, "
                                 "and REF unless it is at OLD now; the move is then a compare-and-swap (git update-ref REF NEW OLD), so nothing moves when REF changed meanwhile. "
                                 "The journal line has verb ref:rewrite and the reason, and a run prepared before the move verifies and is cleaned with it named as a rewrite; "
                                 "local clean, local list, lead compact-check and feature finish follow the applied tip of a run to NEW (one test, lib/merged.py). No working tree, other ref or origin is touched. "
                                 "--deleted: REF is a branch NAME, or origin/NAME for a branch of origin (asked live); it must be absent now, must not be long-lived, and OLD must be a commit. "
                                 "It first journals the commits made with git on the branch since the journal last had it (as a verb that deletes a branch does), then the deletion from OLD to absent "
                                 "(verb ref:deleted, with the reason), so local verify and local clean of a run prepared before accept the deletion and name it as qargi ref deleted. "
                                 "Nothing is moved or deleted: the branch is gone already. A branch deleted and made again is journaled with --deleted, then ref note. Not available in a member run."),
                           examples=["qargi ref record --rewrite agent/fix-names 1a2b3c4 5d6e7f8 --why \"reworded two messages\"",
                                     "qargi ref record --deleted agent/fix-names 1a2b3c4 --why \"deleted by hand after the merge\""]),
            "note": verb("Journal a branch you made by hand, or pushed to origin, so that local verify accepts it", [("REF", "none")],
                         [opt("--why", "a reason, journaled with a local branch", "TEXT"), PROJECT_OPT],
                         desc=("REF (give several) is a branch NAME, or origin/NAME for the branch NAME of origin, whose live value is asked (git ls-remote); the branch must exist now. "
                               "The journal line (verb ref:note) goes from the ref being absent to the value it has now, or, when you noted that ref before, from where the earlier note left it "
                               "(pushing the same branch again), or from absent when the ref was deleted since (by ref record --deleted, or by a verb that deletes branches), so a branch made again with the same name is noted as created; "
                               "a second note is refused when the earlier note's value is not an ancestor of the current one (the ref was rewritten: inspect it; "
                               "qargi ref record --rewrite records a rewrite of an agent branch, or of a release or hotfix branch not yet pushed, that keeps its tree). The note prints the author and subject of the tip, and REF@SHA "
                               "(7 to 40 hex digits) notes REF only while it is at SHA, so the lead notes what it looked at. Nothing is created, moved or pushed. A run prepared before it then verifies with the branch named as one you noted. "
                               "Only a ref that did not exist when the run was prepared (or that you noted before) is accepted this way: a ref that existed then and has moved, "
                               "a deletion that no verb made and you did not record (ref record --deleted), and any ref you did not note stay offending, so a branch the run's agent made or moved is still found. Note only what you made. "
                               "Note a hand move of a branch (a detached one such as gh-pages too) before the next local prepare: a move made after an earlier note and before a prepare can never be journaled afterwards, "
                               "because verify accepts a moved ref only through a chain of lines from the value seen at prepare, and a note starts where the earlier note left the ref. "
                               "When that was missed, re-prepare the runs prepared since (qargi local clean RUN --discard, then prepare again). "
                               "Not available in a member run. The harness's own worktree branches (worktree-bridge-NAME, held by the locked worktree bridge-NAME of the harness) need no note: verify leaves them out."),
                         examples=["qargi ref note feature/search origin/feature/search", "qargi ref note feature/search@1a2b3c4d"]),
        },
    },
    "push-request": {
        "summary": "Ask a program outside to push, when the lead cannot write to origin",
        "desc": ("For a lead whose session has no way to origin. A request is one small JSON file in a commit on a branch of its own (push_request.branch, default push/requests); a program outside collects the branch, "
                 "checks the request and pushes, and its answer arrives as a file in the directory of the answer push_request.mailbox. Only an answer that names push_request.project and push_request.role is for this lead. Without these three every verb here refuses (push-request-unset). "
                 "The commit is made without the work tree, the index or HEAD, the branch is never checked out or merged, and its moves are in the ref journal. The form, the words of the answers and the limits are "
                 "lib/push-request.json; docs/flow/push-requests.md describes them. One request is open at a time. Not available in a member run."),
        "scripts": ["push_request.sh"],
        "verbs": {
            "feature": verb("Ask for the push of feature/NAME as it stands", [("NAME", "none")],
                            [opt("--commit", "the commit in full: where the branch stands, or the commit of a request that is kept and is to be sent again", "SHA"),
                             opt("--old", "the commit that origin has now, in full, or none (default: what the answers and refs/remotes/origin say); the scan starts there only when these know it", "SHA"),
                             opt("--review", "a text for a reviewer that goes with the request, at most 64 KiB", "FILE", "file"),
                             opt("--assume-unreachable-ok", "go on when the shared marshal cannot be asked (audited)"), PROJECT_OPT],
                            desc=("Checked first, and refused when a check fails or cannot be made (nothing waives one): the branch only moves forward from what origin has, a new branch contains origin's develop, no branch carries a merge of develop that origin lacks, the paths and patterns of push_request.owner_first (default /.github/) are as origin's develop has them and no commit to send changes them, the whole suite "
                                  "passed at the commit as feature finish needs it, the secret scan of the commits and of the text of --review passes, no commit has a refused attribution line or a draft of a pack, and no commit to send holds the folder of the requests, a link, a submodule, a file over the limit or the start of a credential. "
                                  "Called again for the same branch and commit it sends the kept request again, the same bytes with the same nonce, whatever the branch does now; after an answer that is final for the request "
                                  "(tip-moved, say) it checks everything anew and makes a new request, and after run-failed and not-supported it refuses (push-request-final). While another request has no answer it refuses (push-request-open), "
                                  "and after an answer to any request that needs a person until one has looked (push-request-unclear)."),
                            examples=["qargi push-request feature search", "qargi push-request answer feature/search"]),
            "develop": verb("Ask for the push of the merge of feature NAME into develop", [("NAME", "none")],
                            [opt("--commit", "the commit in full: where the branch push_request.next stands, or the commit of a request that is kept and is to be sent again", "SHA"),
                             opt("--old", "the commit that origin's develop has now, in full; one that the answers and refs/remotes/origin do not know is refused", "SHA"),
                             opt("--member", "a member of a join, in full (repeat, at most two)", "SHA"),
                             opt("--review", "a text for a reviewer that goes with the request, at most 64 KiB", "FILE", "file"),
                             opt("--assume-unreachable-ok", "go on when the shared marshal cannot be asked (audited)"), PROJECT_OPT],
                            desc=("The merge stands on a branch of its own (push_request.next, default push/develop-next); develop here is not read and moves only after origin has the merge. It has two parents: what origin's develop "
                                  "has, then the head of the feature, which contains it and has the same files. The ref journal has to show that qargi feature finish put it there, which makes the merge and calls this verb; any other merge is refused "
                                  "(push-request-no-finish). By hand it is needed only to send a request again. The head was requested as that feature before, and an answer says that its run passed. The checks of push-request feature hold here too, and so does what it "
                                  "says of a second call."),
                            examples=["qargi push-request develop search"]),
            "answer": verb("Say what came back about a request, and what to do next", [("BRANCH", "none", True)],
                           [opt("--commit", "the request of this commit, in full (default: the newest)", "SHA"), PROJECT_OPT],
                           desc=("BRANCH is feature/NAME or develop; without it the newest request is shown. Exit 0: done. 1: refused or failed. 3: not settled, ask again later. 4: a person has to look, after unclear, a word "
                                 "that is not known, and a file that is too large, is no regular file or does not have the form. An answer names its request by the nonce; one whose branch or commit differs from the kept request is no answer. It is data: none of its words is an approval, and its text is "
                                 "printed quoted. origin-moved with our commit at origin counts as pushed, but not as a passed run. A copy of each answer to a request made here is kept in STATE/push-requests."),
                           examples=["qargi push-request answer", "qargi push-request answer develop"]),
            "looked": verb("Note that a person looked at origin after an unclear answer, so that the request may be sent again", [("BRANCH", "none")],
                           [opt("--commit", "the request of this commit, in full (default: the newest)", "SHA"), PROJECT_OPT, PLAN, APPROVED],
                           desc=("Prints the answers in question and a plan token that covers exactly those; with --plan TOKEN --approved and the words of the person who looked they no longer hold the request back. An answer that "
                                 "comes later needs a look of its own. For a request without any answer it closes the request, so that another one may be made. It sends nothing."),
                           examples=["qargi push-request looked develop", "qargi push-request looked develop --plan TOKEN --approved \"I looked: origin does not have it\""]),
        },
    },
    "release": {
        "summary": "Releases and hotfixes by the git-flow rules",
        "desc": ("release/<version> is cut from develop (a hotfix/<version> from master); its first commit bumps VERSION and dates the changelog and the man page. "
                 "It is pushed and a pull request into master runs CI on the commit that will be released. Finishing merges it into master with --no-ff, "
                 "tags that merge commit, merges the tagged master commit (not the branch a second time) into develop (a hotfix: into the open release branch, if there is one) with --no-ff, "
                 "so master holds no merge commit that develop lacks, and deletes the branch. A release starts only from "
                 "a develop whose head passed the whole suite. Starting, pushing, merging, tagging and publishing need the plan token and an approval: release plan prints one plan for the cut (start, push, finish, site) and one token, "
                 "its approval is recorded once, and those steps then take --plan TOKEN alone; publishing is not in the cut and has its own plan and approval; signing needs your terminal. "
                 "The layout of what a release updates is the project's, set in its answers (all optional): release.version_file (the file that holds only the version; default VERSION; "
                 "none when there is no such file, and the version is then the changelog heading and the tag), release.changelog.unreleased (the heading of the changes to come, default "
                 "'## [Unreleased]'; it may carry the version, as in '## {version} (unreleased)', and is then renamed) and release.changelog.released (default '## [{version}] - {date}'), "
                 "release.version_files (other files that carry the version, a list of paths; default none: start, status and verify warn of the ones that do not contain the version, never bump them), "
                 "release.man_pages (a list of paths; default the man/*.1 files), release.test_command (what release verify runs, a command line or a list of words; default test_command) "
                 "and release.preflight (a command as a list of words, {version} replaced, run by start and push before they change anything; a non-zero exit refuses and shows the tail of its output; "
                 "a hotfix's start does not run it, because master lacks the content the hotfix brings, and its push does, in a copy of the branch). "
                 "release.hotfix_preflight (the same forms) is what a hotfix's push runs instead of release.preflight, in a copy of the branch before anything is pushed, when the stored preflight needs content only the fix has or does not suit a hotfix; default none, and release.preflight runs. "
                 "release.finish_check (a command line, or a command as a list of words, {version} replaced; default none) is run by finish in a copy of the branch once its plan is approved, before anything is merged, tagged or pushed; a non-zero exit refuses and shows the tail of its output, and nothing has moved. "
                 "The project answer gates (an ordered list of {name, command, tier}) replaces test_command and release.test_command when declared: release verify runs the feature-tier gates, then the release-tier gates. "
                 "The release files are the project's too: release.assets_command (the command that builds them, a command line or a list of words with {version} replaced), which "
                 "release assets runs in a clean worktree of the tag, and release.assets (files or globs to attach, {version} replaced), taken in that worktree by release publish. "
                 "release.after_steps is a list of steps ({version} replaced), each a one-line string (a command or a reminder: its text is its name) or an object "
                 "{name, command, who (lead or owner), evidence (what shows it was done)}; the names are distinct. release finish prints them as 'after the release:' lines and records them as pending; "
                 "release step marks one done; qargi never runs them. "
                 "release.notes_file (a file relative to the repository, {version} replaced; default none) is the text release publish uses for the notes, and release push warns when it leaves out an item of the version's changelog section. "
                 "release.changelog.fragments (a directory relative to the repository; default none; the lead's) is for a project that records its notes as files: a fragment is any file in it but README* and .gitkeep. "
                 "With it release start counts the fragments at the base as notes (so --allow-empty-notes is not needed; the plan says how many are to be folded on the branch), and release push and release finish "
                 "refuse, with release-fragments-unfolded, while the directory at the branch head holds a fragment or the released section of CHANGELOG.md has no notes, is missing, or CHANGELOG.md is missing: "
                 "fold them in the fix worktree, commit, then release fix VERSION --record. Without the answer nothing changes, and an empty unreleased section refuses with release-notes-empty, which names the option and the answer. "
                 "A member may not set them: the lead runs them. "
                 "A project with a documentation site on a detached branch sets site.enabled to true, and optionally site.branch (default gh-pages when repo.detached "
                 "lists it) and site.config (the site.json on that branch, default site/site.json, with the hand pages in the folder pages/ beside it): then "
                 "release finish under the approved cut (release plan) does the site step itself after its push, and release finish with its own plan ends with 'next: qargi release site VERSION' (the methodology's after_release step); release status has a site line."),
        "scripts": ["release.sh"],
        "verbs": {
            "plan": verb("One plan and one approval for the whole cut: start, push, finish and site (publish has its own plan)", [("VERSION", "none")],
                         [PROJECT_OPT, HOTFIX_OPT, opt("--date", "the changelog and man page date (default today)", "YYYY-MM-DD"), opt("--keep", "keep the branch when the cut finishes"),
                          opt("--allow-empty-notes", "release although the unreleased section of CHANGELOG.md is empty"),
                          opt("--again", "discard the recorded cut of VERSION and plan anew"), PLAN, APPROVED],
                         desc=("Without --approved it changes nothing: it prints every step of the ceremony with what moves (1 start, 2 push when the repository has an origin, 3 finish, 4 site when "
                               "site.enabled is true) and ONE plan token; publish is named as outside the cut. The start step is planned by release start itself, so its refusals come before a token does. " + RELEASE_TAG_LINE_NOTE +
                               "The push step names fix_paths, kept in the cut record: the paths a fix may change and still go on under this approval, derived from the project's answers (the directory of release.changelog.fragments "
                               "when set, CHANGELOG.md, release.version_file and each of release.version_files; docs/ and the manual pages are outside); a fix that changes any other path is pushed with the push's own plan "
                               "(release fix VERSION --record says which applies), after which the cut goes on from the pushed head. "
                               "Approving it is release plan VERSION --plan TOKEN --approved \"<your go-ahead>\" (the same --date, --keep and --allow-empty-notes): the words are recorded once, with the plan, "
                               "under the state's release directory (PROJECT-VERSION.cut.json), and the audit log gets a release:cut line. Lead only. Then each step is its own verb with --plan TOKEN alone "
                               "(release start, push, finish, site VERSION --plan TOKEN): the words are the record's and appear on that step's audit line, the step runs only when what the plan fixed "
                               "still holds, and each prints the next one. start must find its own plan as it was frozen (the head of the base, the files bumped, the date); push the branch where start left it; "
                               "finish the branch where push left it (the head CI ran on), master and the second target as planned and --keep as planned; site the tag on the commit finish tagged. "
                               "With site.enabled true and an origin, finish does the site step itself under the same approval, right after its push (see release finish); the approval records site_push for it, with the site branch and the push addresses of origin (site_dest, as the plan shows them: credentials left out, a query string shown as ?REDACTED, what follows a # dropped; and site_dest_fp, a sha256 of the addresses exactly as git gives them, which is what is compared; both are in the plan token too, and finish and site refuse when they changed, or when the record has no site_dest or no site_dest_fp), "
                               "and a cut planned with no origin, or recorded before that field existed, does not cover the site step (release site then takes its own plan). Finish under the cut is refused (cut-not-covering) before it moves anything when the cut's push step and the origin remote disagree: planned with no origin and one exists now, or planned with an origin and it is gone; and when the lead replaced a task check of the work in the branch, which the plan of the cut did not show. "
                               "release publish is not a step of the cut: what it creates (the notes and the release files, whose hashes exist only after the tag) is shown by its own plan, so it refuses the cut token (run publish with its own plan and approval). A step that no longer matches "
                               "is refused before anything moves and is run with its own plan and approval (a fix committed after start that changes a path outside fix_paths is pushed that way, release fix --push; one inside them rides the cut); the cut records it and goes on from "
                               "the new state. A step under the cut is the lead's, as approving is: it is refused (exit 2) in a member run and when QARGI_NESTED is set, and a --plan that is not the recorded cut's token (without --approved) is refused naming that a cut is recorded. "
                               "The cut binds the pull request target. Push records the pull request number and head for finish. "
                               "Finish is still the push and tag gate. The cut's words are the owner's, and --ignore-checks WORDS at the call is recorded when used. It covers only checks that cannot be read, or that all passed on a head without a workflow, as finish read them first at that call, and needs a passing release verify at the head. "
                               "Run again, plan shows the recorded cut and which steps ran (release status does too); --again discards it. A cut cannot begin once the branch or the tag exists."),
                         examples=["qargi release plan 0.2.4", "qargi release plan 0.2.4 --date 2026-11-12 --plan TOKEN --approved \"cut 0.2.4\"", "qargi release start 0.2.4 --plan TOKEN"]),
            "start": verb("Cut release/VERSION from develop (hotfix/VERSION from master) and bump the version", [("VERSION", "none")], [PROJECT_OPT, HOTFIX_OPT, opt("--date", "the changelog and man page date (default today)", "YYYY-MM-DD"),
                                                                                                    opt("--allow-empty-notes", "release although the unreleased section of CHANGELOG.md ('## [Unreleased]' by default) is empty"), PLAN, APPROVED, DRY],
                          desc=("Without --approved it changes nothing: it prints the plan (the branch, the base it is cut from and that base's head, the one commit that bumps the version, the files "
                                "the commit changes, the date) and a plan token. Apply it with the same command and --plan TOKEN --approved \"<your go-ahead>\" (the token covers the head of the base "
                                "and the date, so a plan that went stale is refused); the apply creates the branch and writes a line of the audit log. Nothing is pushed. "
                                "The checks below run for the plan too, so a refusal comes before a token does. "
                                "Before anything changes it checks what a release must update and refuses, naming the file and the fix: a man page (man/*.1) needs a .TH line "
                                "with a date and a version field, which the first commit sets to the date and VERSION (the pages are release.man_pages, else man/*.1); a CHANGELOG.md needs content under "
                                "its unreleased heading ('## [Unreleased]', or release.changelog.unreleased). A hotfix does not need that heading when release.changelog.unreleased carries {version} (such a project renames it at a release, so master has none); with any other unreleased heading, the default one included, a master without it is refused for a hotfix as for a release. When it applies, "
                                "the plan says so and the hotfix branch gets the heading for VERSION, empty, above the first heading that follows the released template (else the first of that level, fenced code ignored; at the end when there is none) (the changes are recorded under it on the branch; release finish refuses, before anything is merged, tagged or pushed, while that section of the branch's CHANGELOG.md is missing or empty, and release push runs only the preflight the project set); a release is still refused. The version file is release.version_file (default VERSION; none: no file is bumped). "
                                "release.preflight runs before anything changes; for a hotfix it does not run at start (master does not have the fix, its changelog entry or whatever the check looks for), "
                                "the plan says so, and release push runs it in a copy of the branch before anything is pushed (release.hotfix_preflight, when set, runs there instead of it). A project without a man page or changelog is not checked for that part. A release (not a hotfix) ends by listing what it contains: "
                                "the features merged into develop since the previous tag, the --no-ff merges whose message is \"Merge branch 'feature/...'\", one per line with the short sha. "
                                "When master and the new branch share no history (no merge base: master is one snapshot commit, say) it says so and that release push joins them. "
                                "With the answer release.version_files (a list of paths relative to the repository) it checks, once VERSION is bumped, that each listed file on the new branch "
                                "contains the version (as a whole version: 0.2.1 is not found in 0.2.10) and prints a warning naming the ones that do not: bump these on the release branch "
                                "(release fix makes the worktree). It is a warning, not a refusal, because the files are bumped on the branch start creates; without the answer nothing is checked. "
                                + DRY_NOTE + " For start the temporary worktree in which the plan builds the bump commit is removed again, also when the dry run is interrupted."),
                          examples=["qargi release start 0.2.4 --dry-run", "qargi release start 0.2.4 --dry-run --plan TOKEN"]),
            "status": verb("Show the branch, its commits and whether the whole suite passed at its head", [("VERSION", "none")], [PROJECT_OPT, HOTFIX_OPT],
                         desc=("The full-suite verdict names the command that produced it, when it ran, how long it took and the mode the command names (-j N, shard I/K), from the suite record (a record made before the duration was kept shows the command and the time only). When release.test_command is set and is not that command, "
                               "a line of its own says so: the pass is then not the release gate (release verify runs release.test_command). When the pass at the head was made on another host (feature verify --on), a note says, in the words the release verbs refuse it with, that such a run serves feature finish only, never a release (of develop when there is no release branch). With declared gates a 'gates:' line lists each with its result at the last run. " + REMOTE_NOTE + " " + TAG_NOTE + " "
                               "With release.tag_sign a 'tag_sign:' line says where the owner-signed finish is: 'prepared' (awaiting the owner's signature), 'signed, not pushed', 'push attempted' (the outcome is not known here) "
                               "or 'pushed' with the local steps of finish left, each with the command to run next; while the tag is not released the checks of the GitHub release, the signature and the after-steps are left out. "
                               "Once the finish is done it says whether the tag verifies by its id as the owner's signed tag, or warns that it is not; for a tag whose key was retired (or whose key line expired) and whose owner receipt records the same tag object it reads 'verified at T by KEY, currently unlisted' instead of the warning, and for a tag that no key of this host can check 'cannot be checked here: no key in use on this host' (assets, sign, site and publish refuse the tag in all three cases). "
                               "With release.tag_sign false or unset the line gives what the signature of an existing tag is on this host (signed, unsigned, cannot be checked here, does not verify, not checked), then the setting. " + RELEASE_TAG_LINE_NOTE +
                               "Only when the optional answer release.sign is set (the default is not) and the tag has no GitHub release, it also says 'awaiting signature' "
                               "until qargi release sign recorded a signature that still holds (the list, its .sig and every file it lists unchanged), and then 'VERSION is ready for signing: "
                               "qargi release sign VERSION' when the repository is at the tag with the files built, or what stands in the way; it also says whether a request made by "
                               "qargi release sign VERSION --request is open (its payload's sha256, its expiry and its directory) or expired. "
                               "With owner.signing set to request the hint names only --request, then --signature FILE. "
                               "When site.enabled is true a site line says 'site: not built for VERSION', 'site: built at SHA, not pushed (WHY)' or 'site: pushed' "
                               "(the commit of qargi release site on the site branch). It is pushed only when every push address of origin has it, each asked live (git ls-remote, as the site step asks them), never the fetch address: "
                               "WHY names the push address that lacks it, or says 'origin not checked' and why when an address cannot be asked, or 'no origin remote'. "
                               "With a branch and origin, status shows the pull request scope and reads checks by number (gh pr checks through QARGI_GH). "
                               "It confirms the same open pull request into master at the branch head before and after reading checks. "
                               "All passed requires a successful GitHub Actions run for this pull request, target and commit with every declared job verified. "
                               "It shows each check as pass, fail, pending or skipped and warns if identity or checks cannot be confirmed. "
                               "With release.version_files set, a line says that every listed file contains VERSION on the branch, or warns of the ones that do not (bump these on the release branch). "
                               "A branch that shares no history with master (no merge base) gets a warning that release push joins it. "
                               "For a tag that exists it ends with a checklist of what is left after the release: whether origin has the tag, whether the GitHub release is published or missing, "
                               "for each entry of the answer release.assets ({version} replaced; a glob by its base name) whether the release has it, when the answer release.sign is set, the checksum list of the release files, PROJECT-VERSION.SHA256SUMS, and its .sig, each whether it is attached (UNSIGNED when the .sig is not), "
                               "and the project's own after-steps: the ones release finish recorded, else the optional answer release.after_steps ({version} replaced). Each is shown "
                               "as '[done] NAME (WHO, TIME, evidence: TEXT)' or '[pending] NAME (WHO): COMMAND', the done ones first and the pending ones last; a pending step of the owner reads "
                               "'waits for the owner: run COMMAND', and a step that needs evidence says so. qargi release step marks one done; the list is kept in a file under the state directory.")),
            "verify": verb("Run the project's whole test suite on the release branch (develop's head before it starts) and record the result", [("VERSION", "none")],
                           [PROJECT_OPT, HOTFIX_OPT, opt("--strict", "refuse, before anything runs, when a CI job matches no declared gate name"), WAIVE_ENV_OPT, QUEUE_WAIT_OPT, PLAN, APPROVED],
                           desc=TAG_NOTE + " " + TRAILER_FINISH_NOTE + "Nothing is run then, nor when a task check failed on a commit of this branch since release start and was not cleared (task-check-failed, task-check-missing; docs/flow/task-check.md). The exit status stays the suite's result. The command is release.test_command when the project sets one, else test_command. " + GATES_NOTE + " " + ENV_NOTE + " "
                                 "Before it runs, it reads the workflow files of the tree it verifies (.github/workflows/*.yml and *.yaml; standard library only, no YAML library: the job ids under jobs: and the name: line of each job) "
                                 "and warns on standard error, naming each job whose name and id match no declared gate name, is not listed in a gate's ci_jobs and is not listed in the optional answer ci.not_gates (the jobs that are aggregate or publish jobs and not gates). "
                                 "A job a gate lists in ci_jobs is reported as a note, covered by that gate. With no gate declared it prints one note naming the jobs instead of a warning each. "
                                 "A name listed in ci_jobs or ci.not_gates that no workflow has is a warning. A job whose name cannot be read (an expression, a block scalar, a flow mapping) "
                                 "is reported as unknown, a note and never a failure. --strict refuses (exit 1, nothing run) when any job matches no gate name (the listed ones match), also with no gate declared. Without a workflow it prints nothing new. "
                                 "On the release branch, with release.version_files set, it also shows whether every listed file contains VERSION (a warning for the ones that do not). " + OTHER_RUNS_NOTE + " " + QUEUE_NOTE + " " + SUITE_FAIL_NOTE),
            "fix": verb("Make a worktree on the release branch to commit a fix in, and push the fix again with --push", [("VERSION", "none")],
                        [PROJECT_OPT, HOTFIX_OPT, opt("--push", "push the committed fix: the same as release push (the plan token and approval below)"),
                         opt("--record", "journal the commits made with git on the branch, and say whether they are inside the cut: the lead's, no plan, no token, no approval; exclusive with --push, --plan and --approved"),
                         PLAN, APPROVED, DRY],
                        desc=("For the pull request whose checks failed, or a change review asked for. Without --push it creates the worktree of release/VERSION (hotfix/VERSION with --hotfix) "
                              "under the worktree root (worktrees.root, default <state>/worktrees/<project>/<branch>), prints 'worktree: PATH' and the next step, and changes nothing else; "
                              "run again it names the same worktree. Fix there, commit on the branch, then run it with --push (or release push), which asks for a plan token and an approval, "
                              "pushes the branch and updates the open pull request, whose checks run again. Refused when the branch does not exist or the tag VERSION does (then it is a hotfix). "
                              "release finish removes the worktree with the branch when it is clean. "
                              "--record is a record of fact, like ref note: the lead's (a member run, and a call nested in an approved apply, are refused, exit 2), with no plan, no token and no approval, "
                              "and exclusive with --push, --plan and --approved (a usage error, exit 2). It journals the commits made with git on release/VERSION (hotfix/VERSION with --hotfix) in the ref journal, "
                              "with or without a cut, so a run prepared before them verifies; the head of the branch must follow the cut's anchor (the latest of the heads recorded for fix, push and start) along first parents, "
                              "else it is refused with cut-branch-moved. Then it says where the commits stand. With a live cut it checks every commit since the anchor against the paths the cut plan names, "
                              "fix_paths (release plan prints them: the directory of release.changelog.fragments when set, CHANGELOG.md, release.version_file and each of release.version_files; "
                              "docs/ and the manual pages are outside, a manual page being generated from the code): when all are inside it records fix in the cut and says 'inside the cut: push goes on under its approval'; "
                              "otherwise it records nothing in the cut and prints the notice cut-fix-outside with the commits that leave the paths (three and +N), 'outside the cut: push will take its own plan'. "
                              "It exits 0 either way: the journal is written and nothing was asked. Release push and fix --push make the same catch-up and the same check, so a lead who never ran --record "
                              "gets the same answer: inside, the push passes under the cut's token and records fix and push; outside, the cut's token is refused with cut-fix-outside, and release push VERSION without it "
                              "has its own plan, which lists every commit since the anchor and takes the owner's approval. A push under its own approval records the push in the cut (head and own_plan) and leaves the cut live, "
                              "anchored at the pushed head: the commits before it are no longer counted, and a later fix inside the paths goes on under the cut again. "
                              + DRY_NOTE + " With fix it is for --push only (a usage error, exit 2, without it)."),
                        examples=["qargi release fix 0.2.4", "qargi release fix 0.2.4 --record", "qargi release fix 0.2.4 --push --dry-run"]),
            "push": verb("Push the branch and open the pull request into master", [("VERSION", "none")], [PROJECT_OPT, HOTFIX_OPT, PLAN, APPROVED, DRY],
                         desc=REMOTE_NOTE + " The plan says what is pushed ('push: yes, to origin/BRANCH') and where the pull request merges ('merge into: master'). When release.notes_file is set the plan reads that file and the VERSION section of CHANGELOG.md at the head of the branch and warns of the items of the section that the file "
                              "does not mention (never a refusal; the plan still has its token). An item is a line at the margin that starts with -, *, + or a number and a dot; it is mentioned when its leading `backticked term`, "
                              "else its first three words, occurs in the file, ignoring case and spacing. A notes file that is not on the branch is a warning. When release.preflight is set it runs in a copy of the branch once the plan is approved, before anything is pushed; a non-zero exit refuses. "
                              "On GitHub.com, gh pr list must find at most one open pull request from the branch of the repository in repo.url, and an existing one must target master. Pull requests from forks are left out. A list of more than 100 refuses. "
                              "The plan binds its number and the live origin head. Push confirms the same number at the pushed commit before reporting 'updated PR #N'. "
                              "While GitHub still shows the head from before the push and nothing else changed, it looks again for up to 15 seconds. If that is not enough it fails, and the same command under a cut goes on from the head the cut pushed. "
                              "Before creating a pull request, push uses the GitHub API to confirm the branch at the pushed commit in repo.url. If that fails, the branch was pushed but no pull request is opened. "
                              "After creation it verifies the number returned by gh pr create and the head commit. Conflicting identities refuse even with approval. "
                              "If lookup is unavailable the plan warns that it can only push the branch. This needs the push's own approval even under a cut. Applying it runs the push gates and reports failure after the push. "
                              "On other forges, open the pull request yourself. Uncommitted changes get a warning and only committed changes are pushed. "
                              "When master and the branch share no history (no merge base: git would refuse to merge unrelated histories, as with a master that is one parentless snapshot commit) "
                              "the plan has the line 'join the history of master': once approved, master is merged into the branch with -s ours --allow-unrelated-histories, in a temporary worktree, "
                              "as a new commit after the version bump and before the push, so CI runs on the joined head and release finish is an ordinary --no-ff merge. The tree of the branch must be the same "
                              "before and after (checked, with the parents of the commit); otherwise nothing moves and nothing is pushed, and a join whose tree adds or changes a path under .qargi-drafts/ "
                              "is refused first by name (exit 1, code draft-not-mergeable). The plan token covers the join and master's head. "
                              "A branch that is checked out in a worktree with uncommitted changes is refused for the join. "
                              "A head that adds or changes a path under .qargi-drafts/ since it parted from master (every path of the head when the two share no history, or when there is no master), "
                              "a release fix commit that carries a draft for one, is refused the same way (exit 1, code draft-not-mergeable) before any plan, and the head that is pushed, the join included, "
                              "is checked again right before the push: nothing is pushed. Right before the push qargi secret-scan runs over what it sends: from the tip origin has for "
                              "the branch (asked live, at every push address when origin pushes elsewhere than it fetches: remote.origin.pushurl, url.X.pushInsteadOf or a second url), else from origin's master, else the whole history of the head; a finding the project's allowlist does not allow, gitleaks "
                              "missing from PATH or a scan that errs refuses (exit 1, code push-secret-scan, with the verdict line) and nothing is pushed: a missing or skipped "
                              "secret scan is a failed check. qargi release fix VERSION --push is this verb and is held to the same scan. "
                              + TRAILER_FINISH_NOTE + "Nothing is pushed then. A commit that origin has already cannot be reworded: the owner replaces origin's branch by hand, or the version is abandoned. "
                              + TRAILER_PLAN_NOTE + ", and its own token covers the rule; the token of a release cut does not, and a step under the cut reads the rule as the answers hold it then. "
                              "When the project's answer release.changelog.fragments is set and the directory at the head of the branch still holds a fragment, or the section of VERSION in CHANGELOG.md has no notes, is missing, "
                              "or CHANGELOG.md is missing, it refuses with release-fragments-unfolded: fold them in the fix worktree, commit, then qargi release fix VERSION --record. "
                              "Commits since the cut last stood that change a path outside the cut's fix_paths refuse the cut's token with cut-fix-outside (see release fix --record). " + DRY_NOTE,
                         examples=["qargi release push 0.2.4 --dry-run", "qargi release push 0.2.4 --dry-run --plan TOKEN"]),
            "finish": verb("After the checks pass: merge into master, tag, merge the tagged commit back, delete the branch, push", [("VERSION", "none")],
                           [PROJECT_OPT, HOTFIX_OPT, opt("--keep", "keep the branch"),
                            opt("--ignore-checks", "pass over checks that cannot be read, or that all passed on a head without a workflow, in your own words. Needs a passing release verify at the released head. Checks that were read and did not pass, and a missing, wrong or ambiguous pull request, still refuse. The audit log records WORDS, the reason and the scope when used", "WORDS"),
                            PLAN, APPROVED, RESOLVED_OPT],
                           desc=("A task check that failed on a commit of the release or hotfix branch since release start, and was not cleared, refuses in the plan and at the apply (task-check-failed, task-check-missing; docs/flow/task-check.md); "
                                 "for a branch without a recorded start the plan says that only the commits that develop (a hotfix: master) does not have were looked at, which no cut covers; "
                                 "a check that the lead replaced is named in the plan, and the approval of a cut does not cover it (cut-not-covering): the finish then takes its own plan and the owner's words. A release or hotfix branch that adds or changes a path under .qargi-drafts/ since it parted from master is refused (exit 1, code draft-not-mergeable), before the plan: "
                                 "a draft enters the library from its run (qargi skill|tool import --from-run), and merged into master it would ship pack content nobody approved as a pack. "
                                 "Each merge it builds, into master and into the second target, is held to the same rule before anything is tagged, recorded, pushed or moved: "
                                 "a merge whose tree adds such a path (a conflict resolved by hand with --resolved included) is refused the same way and the kept resolution is named. "
                                 + TRAILER_FINISH_NOTE + TRAILER_MERGES_NOTE + TRAILER_PLAN_NOTE + ", and its own token covers the rule (the token of a release cut does not). A hotfix that goes into the open release "
                                 "branch pushes that branch too, so it is also refused for such a line in a commit of the release branch that origin does not have yet. A finish resumed after its push, or prepared for "
                                 "the owner's signature before the rule was switched on, is not read again. "
                                 "The plan names the merge destinations ('merge into: master ...', then the tag into develop or the open release) and whether it pushes ('push: yes, to origin/master, origin/develop and the tag', or 'push: no' when the repository has no origin). "
                                 "On GitHub.com the plan binds one open pull request by number, repository (repo.url), target master, release or hotfix branch and exact head commit. "
                                 "Apply confirms the same identity. Another base, a stale head or multiple matches refuse even with --ignore-checks. Pull requests and runs of forks are left out: they neither block nor count. "
                                 "The GitHub CLI needs Actions and contents read access. One workflow declares its required jobs in a # qargi-release-checks: JSON list and records the event in its run name (see docs/flow/git-flow.md). "
                                 "Without these lines in a workflow of the released commit the checks are rejected, and the refusal gives the reason and the lines to add. "
                                 "Use the documented run-name line exactly. Finish requires the event and run association to match the pull request number, base and head. Each required check must link to its distinct successful job in the latest run. Finish reads checks again at final confirmation, including signed retries. "
                                 "The plan lists the checks (gh pr checks by number) and refuses, without a token, while they have not passed. The same rule decides at the plan, the apply, the final confirmation and the resume of a signed finish. "
                                 "Checks that were read and did not pass always refuse: one fails or is pending, the run evidence is rejected, or none is reported although the released commit has a workflow under .github/workflows/. "
                                 "So does a missing pull request, which release push opens. Checks that cannot be read refuse too, unless --ignore-checks WORDS is given and the whole suite has a recorded pass "
                                 "(release verify VERSION) at exactly the released head, whose tree the merge into master must have. Cannot be read means: gh is missing or not signed in, a lookup or its decoder failed, the forge is not GitHub.com, "
                                 "or no checks are reported and the released commit has no such workflow. The same words and local pass are needed when the released commit has no such workflow and every reported check passed: the checks of another CI service, which qargi cannot prove. "
                                 "One of them that failed, is pending, was cancelled or skipped, or has an unknown result refuses whatever words are given. A release may remove workflow files: a line that starts with 'warning:' names each one that master has and the released head does not, at every phase, and so does the reason of a state that words can cover, in the plan token and in the audit log. The words cover only the state of the checks that the plan showed. The plan token binds that state, and a prepared finish records it. "
                                 "Other forges need these words and that local pass, under a cut too, whose token never covers the push there. Without origin a passing local whole-suite run is required. "
                                 "A clean worktree that release fix made is removed with the branch. "
                                 "The second merge is of the master merge commit that carries the tag (message \"Merge tag 'VERSION' into develop\"); it may conflict, usually over the version number (the model says so), "
                                 "and the message then names the tag and the short sha of that commit, which is kept in a .master file beside the worktree and used again only when it is a merge of the current master and the branch head. "
                                 "Nothing moves then: resolve in the worktree "
                                 "the message names, which holds a merge of that commit, commit, and run the same command with --resolved. It refuses a branch whose manual page has an empty .TH date or version, "
                                 "and, when release.version_file is none, one whose changelog has no section for VERSION. When release.finish_check is set the plan lists it, and once the plan is approved it runs in a copy of the branch before any merge, tag or push "
                                 "(a non-zero exit refuses with the tail of its output; nothing was merged, tagged or pushed). It also refuses, with the fix, a branch that shares no history with master (no merge base): "
                                 "run release push first, whose plan joins the history of master. " + REMOTE_NOTE + " "
                                 "Before the intent record, the tag, the push or any ref it runs qargi secret-scan over exactly the commits it puts on master (the tag is on the master merge, "
                                 "so its commits are master's) and on the second target: from the tip origin has of the branch, asked live, to the new tip. When origin lacks the branch, the push creates it with every commit "
                                 "of the new tip that origin has on no ref, so the scan starts at the commit of the new tip's history that origin has on any ref (asked live, git ls-remote origin) and leaves the fewest commits to scan, "
                                 "else it is the whole history of the new tip, which it is also when origin cannot be asked. When origin pushes elsewhere than it fetches (remote.origin.pushurl, url.X.pushInsteadOf or a second url), "
                                 "the branch is asked at every push address and the scan starts at the tip they all have, else it is the whole history of the new tip (a push address lacks the branch or cannot be asked). "
                                 "With no push it is from the branch before the merge. A finding the project's allowlist does not allow, gitleaks missing from PATH or a scan that errs refuses (exit 1, code "
                                 "finish-secret-scan, with the verdict line; master and the second target not moved, nothing tagged or pushed): a missing or skipped secret scan is a failed check. "
                                 "When the answer release.after_steps lists steps (a string, or an object {name, command, who, evidence}; {version} replaced), it prints each as an 'after the release: [pending] NAME (WHO): COMMAND' line, never runs them, and "
                                 "records them as pending under the state's release directory (PROJECT-VERSION.after.json) for release status and release step. "
                                 "It ends with a 'next: ...' line for each after_release step of the methodology whose answer is true: with site.enabled, "
                                 "'next: qargi release site VERSION'. Under the approved cut (qargi release plan) whose steps include site and whose record says the approval covered the push of the site branch (site_push, written when the cut was planned with an origin), it does that step itself after its push, which is final: "
                                 "it builds the site of the new tag, commits it on the site branch and pushes the site branch to origin as it stands then, with any local commits on it that origin does not have, under the cut's one approval, "
                                 "and prints no next line for it. Without site_push true (a cut planned with no origin, a record that lacks the field, or one whose steps have no push) it does not run the site step and ends with the next line as before, and release site --plan CUT is refused with cut-not-covering. When a later release is on the site branch (its site.json, or origin's as the last fetch or push left it, records a later version) finish does not run the site step: the cut does not cover a site that would replace that release, so finish says that the site of VERSION takes its own plan and approval, and the next line names release site VERSION with its own plan (the plan of the cut says so before the approval). If the build or the push of the site fails, the release stands as pushed, finish prints what failed, exits 1 and names the retry, "
                                 "qargi release site VERSION --plan TOKEN (the cut's token). A finish that was cut off after its push resumes under the cut's token and does the site step once. "
                                 "With site.enabled not true nothing of this applies. "
                                 "When the answer release.tag_sign is true the owner signs the tag, and finish runs in two parts under one lock per release, with the state recorded under the state's "
                                 "intent directory (prepared, signed, push-attempted, completed). The first part (its plan says so; the cut's approval covers it) builds the two merges and holds them under "
                                 "refs/qargi/pending/VERSION/, moves no branch, makes no tag, pushes nothing and exits 4: the finish awaits the owner's signature "
                                 "(qargi release sign-tag VERSION --key FILE at the owner's terminal, or --request and then --signature FILE for a signature made on the owner's signing machine). Run again then, finish prints the plan of the push with its own token, which binds the project, the version, "
                                 "the old and new ids of master, the second target and the tag ref, the exact signed tag object (verified again by its id against the owner's signers), the push "
                                 "addresses, the prepared pull request identity, the key's fingerprint, the signers file, --keep, --ignore-checks and the state of the checks it shows. The token of the first part and the cut's token are refused (plan-stale, "
                                 "cut-not-covering), so the push of a signed tag always takes the owner's words. Before the push it checks again the branch head, the pull request's checks, "
                                 "the inputs of the preparation, the owner's trust, the remote's heads (they must be where the plan saw them) and that the tag is absent at the push address; then it "
                                 "pushes master, the second target and the tag in one atomic push, each by its exact old id. A push whose answer was lost (state push-attempted) is resolved by "
                                 "asking the remote before anything is pushed again: the new heads there complete the finish, the old ones push again, anything else refuses (push-uncertain). "
                                 "A confirmed replacement pull request can invalidate the preparation even while it awaits a signature. "
                                 "When preparation inputs moved, a separate plan gives the preparation up: it removes any open signature request and deletes the pending refs and the tag ref it made, each by its id, and never a tag "
                                 "it did not make (a tag of that name that is not the signed one refuses, tag-foreign). Origin with more than one push address is refused (push-dest-multiple). "
                                 "With no origin the second part moves master and the second target here, under its own plan. With release.tag_sign false or unset, finish works as above in one step. "
                                 + RELEASE_TAG_LINE_NOTE.strip())),
            "sign-tag": verb("Sign the release tag of a prepared finish with your own key, on your own terminal or on your signing machine", [("VERSION", "none")],
                             [PROJECT_OPT, HOTFIX_OPT, opt("--key", "your signing key: an ssh private key file, or the handle of a security key (sk); a full path. Signs here, at your terminal; not with --request or --signature", "FILE", "file"),
                              opt("--request", "write the request for a signature made elsewhere: the payload (the tag object without its signature) and its request file under the state directory (sign-requests/PROJECT-VERSION-tag/); nothing is signed and no ref moves; with no key and no terminal"),
                              opt("--renew", "with --request: make a new request even though the open one has not expired (its payload has a later tagger time, so a signature of the old one fits nothing)"),
                              opt("--signature", "take in the signature of the open request, made on your signing machine (ssh-keygen -Y sign -n git over the payload file): the .sig file", "FILE", "file")],
                             desc=("Before signing, writing a request or accepting a signature, qargi rechecks the prepared pull request identity. If that identity cannot be confirmed, the preparation and any request are kept. "
                                   "There are three ways to give the signature, and one of --key, --request and --signature is needed (they exclude each other, exit 2). --key signs at this terminal, "
                                   "as described below. --request is for an owner whose key is on another machine: it makes the checks --key makes, then writes the payload PROJECT-VERSION.tag "
                                   "(exactly the tag object without its signature) and beside it the request PROJECT-VERSION.tag.request in a directory of mode 0700 under the state directory, "
                                   "and records it in the prepared finish; the state stays prepared, no ref moves and nothing is signed. Run again while the request is open (72 hours) it shows the same bytes; "
                                   "--renew, or a request past its expiry, makes a new one. On the signing machine ssh-keygen -Y sign -n git PROJECT-VERSION.tag writes PROJECT-VERSION.tag.sig. "
                                   "--signature FILE takes that file in: the finish has an open request (sign-request-none, sign-request-expired), nothing moved since it was made (sign-request-stale), "
                                   "the payload rebuilt from the record is the one requested (sign-request-mismatch) and the signature verifies against the owner signers file as it is now (a security key's "
                                   "touch and PIN flags are checked in the signature); it then goes the way --key goes, with the payload and the signature as the tag object. The same file again "
                                   "verifies and changes nothing; another one, or the finish past the signature, is sign-request-used. --request and --signature need no terminal. "
                                   "With the owner answer owner.signing set to request, --key is refused (sign-on-host-off, exit 1, before the key is touched) and only --request and --signature sign the tag. "
                                   "Under it the hints name only --request, then --signature FILE. "
                                   "For a project whose answer release.tag_sign is true (otherwise this exits 2 and nothing changes), after release finish VERSION prepared the finish "
                                   "(the merges held under refs/qargi/pending/VERSION/). Before it signs it shows the project, the version, the full id of the commit the tag names "
                                   "(the master merge), the two merges and where the push goes; then it signs the annotated tag object VERSION in the git namespace with your key, "
                                   "attached to your terminal (a security key asks for its touch and PIN there; the passphrase of a file key never passes through qargi), "
                                   "verifies the object by its id against the owner's signers, records it (state signed, and a receipt under the state's release directory) and makes "
                                   "the tag ref create-only. It moves no branch and pushes nothing: release finish VERSION then shows the plan of the push, with its own token. "
                                   "Run again on a signed finish it verifies the tag again and makes a tag ref a cut-off run had not made. Refused: a tag of that name that is not "
                                   "the signed one (tag-foreign; it is left as it is), a preparation whose inputs moved, a finish that is not prepared, a key that is not the owner's "
                                   "or not allowed by the signers, stdin that is no terminal (--key) and a qargi run from a checkout rather than the installed tool (code sign-checkout); "
                                   "refused (exit 2) in a member run and when QARGI_NESTED or QARGI_ACTOR is set: the lead or the owner runs the three forms, never a member. "
                                   "Nothing is signed or recorded when it is refused. release status says whether a request is open or expired; giving the preparation up, or completing the finish, "
                                   "removes the request directory."),
                             examples=["qargi release sign-tag 0.4.0 --key ~/.ssh/id_ed25519_sk", "qargi release sign-tag 0.4.1 --hotfix --key /path/to/key",
                                       "qargi release sign-tag 0.4.0 --request", "qargi release sign-tag 0.4.0 --request --renew", "qargi release sign-tag 0.4.0 --signature acme-0.4.0.tag.sig"]),
            "step": verb("Mark an after-release step of VERSION done, with the evidence", [("VERSION", "none"), ("NAME", "none")],
                         [PROJECT_OPT, opt("--evidence", "what shows the step was done, one line (a line to quote); required when the step's answer has an evidence", "TEXT"),
                          opt("--again", "record a step that is marked done already once more")],
                         desc=("NAME is the name of a step of the answer release.after_steps as release finish recorded it for VERSION (a string step is named by its text; {version} replaced). "
                               "It records the time and the evidence text in the record under the state's release directory (PROJECT-VERSION.after.json), which release status shows as "
                               "'[done] NAME (WHO, TIME, evidence: TEXT)'. It changes only that record: it never runs the step's command, which is the lead's or the owner's to do first. "
                               "Refused: a step that needs evidence (its answer has an evidence) without --evidence; a NAME or VERSION the record does not have (the message lists the names); "
                               "a step already marked done, unless --again. A lead's verb: a member's guard refuses it."),
                         examples=["qargi release step 0.2.3 'announce 0.2.3 to the list'", "qargi release step 0.2.3 'post the notes' --evidence 'the address of the post'"]),
            "assets": verb("Build the release files of the tag VERSION in a clean worktree of it, with the project's release.assets_command", [("VERSION", "none")],
                           [PROJECT_OPT, opt("--recreate", "remove the existing asset worktree of VERSION and build again from the tag")],
                           desc=("Makes a clean detached worktree of the tag VERSION under the state directory (release-assets/PROJECT-VERSION), runs the answer release.assets_command in it "
                                 "(a command line, run by bash -c, or a list of words with {version} replaced and no shell; QARGI_RELEASE_VERSION is set) and records the worktree, so the "
                                 "repository's own checkout is never touched. It prints where the files are and the next command: qargi release sign VERSION when release.sign is set, "
                                 "else qargi release publish VERSION. release sign and release publish then take the files from the worktree: release.assets "
                                 "and relative --asset or --asset-dir names are looked up there, and the checksum list of release sign, PROJECT-VERSION.SHA256SUMS, with its .sig, is written there. " + RELEASE_TAG_OWNER_NOTE + "Refused when release.assets_command is not set, when the tag is missing, when the "
                                 "worktree exists already (--recreate removes it and builds again; its files may be signed) and in a member run or when QARGI_NESTED is set (exit 2). "
                                 "A command that fails leaves the worktree for you to look at and records nothing. It changes no branch and needs no plan token: it runs the command "
                                 "the lead put in the answers."),
                           examples=["qargi release assets 0.2.3", "qargi release assets 0.2.3 --recreate"]),
            "sign": verb("Sign the release files as one checksum list, with your own key at your terminal or on your signing machine, and record that they verify", [("VERSION", "none")],
                         [PROJECT_OPT,
                          opt("--request", "write the request for a signature made elsewhere: the list PROJECT-VERSION.SHA256SUMS and its request file under the state directory (sign-requests/PROJECT-VERSION-files/); nothing is signed or written beside the release files; no key and no terminal"),
                          opt("--signature", "take in the signature of the open request, made on your signing machine (ssh-keygen -Y sign -n qargi-release-file/1 over the list): the .sig file", "FILE", "file")],
                         desc=("Signing is optional and off by default: it applies only to a project whose answers hold release.sign (otherwise this exits 2 and nothing else changes), and release.sign needs release.assets. "
                               "What is signed is one file, the checksum list PROJECT-VERSION.SHA256SUMS: six header lines (# qargi-release-files/1, then # project, # version, # tag with the tag object's id, # commit and # created), "
                               "then 'SHA256  NAME' for every file of release.assets, sorted by name, so sha256sum -c passes on it. The list covers every file release publish uploads and is itself published, with its .sig. "
                               "It is written beside the release files (in the release asset worktree of qargi release assets, else the repository) with PROJECT-VERSION.SHA256SUMS.sig. "
                               "Run it in your terminal, in the project's repository checked out at the tag (git checkout --detach VERSION, with the release files built from it), or after qargi release assets VERSION, "
                               "which builds them in a worktree of the tag that sign then uses in place of the repository (the files are listed, signed, verified and recorded there): "
                               "after finish, before publish; the tag must be an annotated tag. " + RELEASE_TAG_OWNER_NOTE +
                               "With no option the list is signed here with the owner's key by the owner signing helper (lib/owner_sig.py), as release sign-tag signs the tag: "
                               "only from the installed copy of qargi, with ssh-keygen from a fixed system path (never PATH), in an environment built from nothing (no ssh agent, askpass program or security key provider), "
                               "in the fixed namespace qargi-release-file/1 (no answer names it, so a list signature is never valid as a tag, a grant or a check record), by owner.principal: "
                               "release.sign.key must be a key the owner signers file lists for that principal and namespace (a security key, which asks for its touch and PIN, or a passphrase-encrypted "
                               "software key kept outside every repository, run and qargi directory; owner.application names the security key's application). Each file is read once: "
                               "what is signed is shown first (the list, with the size and sha256 of every file, the project, the version and the tag's commit), the bytes shown are the bytes signed and verified, "
                               "and the .sig is written whole; ssh-keygen asks on your terminal, so the passphrase or PIN never passes through qargi, a log or an agent. A key that is not listed, a "
                               "member run, a checkout or no terminal is refused ('the owner signature is refused [CODE]') and nothing is recorded as signed. "
                               "--request is for an owner whose key is on another machine: it makes the checks, lists the files and writes the payload (the list) and its request file "
                               "PROJECT-VERSION.SHA256SUMS.request (kind release-files) in a directory of mode 0700 under the state directory, and records the request; nothing is signed and nothing is written beside the release files. "
                               "Run again while the request is open (72 hours) and the files are as listed it shows the same bytes. On the signing machine ssh-keygen -Y sign -n qargi-release-file/1 PROJECT-VERSION.SHA256SUMS writes the .sig. "
                               "--signature FILE takes it in: the request is open (sign-request-none, sign-request-expired), was made for the tag object as it is now and every listed file is still what the list says "
                               "(sign-request-stale, naming the file that changed), the list rebuilt from the record is the one requested (sign-request-mismatch) and the signature verifies against the owner signers file as it is now; "
                               "the list and its .sig are then written beside the release files and recorded as if signed here. The same file again verifies and changes nothing; another one is sign-request-used. "
                               "--request and --signature exclude each other (exit 2) and need no terminal. With the owner answer owner.signing set to request, signing here with release.sign.key (no option) "
                               "is refused (sign-on-host-off, exit 1, before the key or the terminal is looked at) and only --request and --signature sign the list, and the hints name only --request, then --signature FILE. Then release.sign.verify_command (a list of words, no shell) "
                               "runs after the signing has ended, confined: an environment built from nothing and a private HOME, stdin /dev/null, no terminal (its output is shown through a pipe), "
                               "and where the host has bwrap also a new /dev with only the standard nodes (no security key), no network, an empty home directory, /tmp and /run, the key file hidden and "
                               "the signed files read-only; without bwrap it says that the command can still reach this user's files and the device nodes. The result, the tag object and commit, the hash of the list and its signature, "
                               "the files it lists and the owner key's fingerprint are recorded under the state's release directory (a list that changed between signing and recording is sign-failed). "
                               "Refused (exit 1) when stdin is no terminal (without an option), HEAD is not exactly the tag VERSION, on a branch other than master, or a tracked file is modified; "
                               "refused (exit 2) in a member run, when QARGI_NESTED is set or when release.sign is not set. The lead or the owner runs it, never a member. The answers: release.assets, "
                               "release.sign.key (the owner's private key file; only to sign on this host), optionally release.sign.verify_command, and owner.principal and owner.application."),
                         examples=["qargi release sign 0.4.0", "qargi release sign 0.4.0 --request", "qargi release sign 0.4.0 --signature acme-0.4.0.SHA256SUMS.sig"]),
            "publish": verb("Create the GitHub release of an existing tag, with its changelog section (or a notes file) as the notes and the assets attached", [("VERSION", "none")],
                            [PROJECT_OPT, PLAN, APPROVED,
                             opt("--asset", "attach this file to the release; repeat for several, on top of the answer release.assets. A relative name is taken in the release asset worktree (qargi release assets) when there is one, else in the repository; a full path must lie in a worktree of the repository", "FILE"),
                             opt("--asset-dir", "attach every regular file of this directory (not its subdirectories), named like --asset; repeat for several", "DIR"),
                             opt("--notes-file", "take the notes from this file (relative to the repository) instead of the changelog section; the answer release.notes_file does the same", "FILE")],
                            desc=("For a tag that has no GitHub release, for example one pushed before the release workflow existed. The plan shows the tag, its commit, "
                                  "the notes (the VERSION section of CHANGELOG.md at the tag, found by release.changelog.released, or the notes file), the sha256 of every asset and the command: gh release create VERSION "
                                  "--verify-tag --title \"PROJECT VERSION\" --notes-file FILE ASSET... (gh is run through QARGI_GH, default gh, and must be logged in); the token covers "
                                  "the notes and the assets. A release on GitHub.com holds at most 125000 characters of notes: a changelog section over that is shortened by the rule the release workflow uses "
                                  "(lib/release_notes.py; a paragraph that says so and links the section in CHANGELOG.md at the tag, every entry that begins with the bold word Action (one that asks the reader to act), then the headings and entries "
                                  "in their order up to the last whole entry that fits, and a line with how many entries are not shown), the plan says so with the characters it keeps, and the token covers the shortened "
                                  "text that is sent; a notes file over the limit is never rewritten and refuses the plan (release-notes-too-long). The assets are --asset, the files of --asset-dir and release.assets (names or globs, {version} replaced; a glob that matches nothing refuses), regular files inside the asset worktree "
                                  "of qargi release assets, the repository or another worktree of it (a symbolic link that leaves them, a path with a .git component and two files of one base name are refused), attached by the same call that creates the release. "
                                  "Each asset is read once into a private snapshot (a directory of mode 0700 under the state directory, removed when the verb ends): the sha256 the plan shows, the checks and the files gh uploads are those copies, so a file that changes after it was read is not what is uploaded. "
                                  "It refuses when GitHub has the release already, when the tag is missing, when the notes are empty, and, when the answer release.sign is set, until "
                                  "qargi release sign recorded an ok for VERSION and neither the signed checksum list nor its .sig changed since (without release.sign, which is the default, there is no such wait); --verify-tag makes gh refuse a tag that is not on origin. "
                                  "With release.sign, the list PROJECT-VERSION.SHA256SUMS and its .sig are attached too, as signed (an asset of that name must be that file), and every other asset must be in the list with its name and sha256, "
                                  "or the plan refuses (a list made for another tag object is refused too: sign again). "
                                  + RELEASE_TAG_OWNER_NOTE + "Publish then also asks the publication repository (repo.url, gh api repos/OWNER/REPO/git/ref/tags/VERSION) which object its tag is: another object refuses the plan (tag-foreign), no tag refuses it, "
                                  "and a question not answered is said in the plan and refuses the apply. The plan shows the tag object and the token covers its id; after the release is created the apply asks again, "
                                  "says so when the tag there changed meanwhile (the release may be of another tag), and else adds its verification to the owner receipt (receipts.publish). "
                                  "Needs the plan token and an approval; a member run cannot publish. The token of a release plan (the cut) is refused for it: publish has its own plan.")),
            "site": verb("Build the documentation site of the tag VERSION, commit it on the detached site branch and push the branch to origin", [("VERSION", "none")],
                         [PROJECT_OPT, PLAN, APPROVED],
                         desc=("Only when the answer site.enabled is true. " + RELEASE_TAG_OWNER_NOTE + "The plan then shows the tag object and its token covers the id. The source is the tree of the tag VERSION (its CHANGELOG.md, VERSION, README.md and "
                               "lib/commands.py, from which the reference is generated); the hand pages and site.json are those of the site branch (site.branch, "
                               "default gh-pages when repo.detached lists it; site.config, default site/site.json, with the hand pages in pages/ beside it). "
                               "lib/site.py builds it in a temporary worktree of the site branch: the site.json records release VERSION. The build checks the site, "
                               "but its output (_site/) is not committed, because a Pages build of the branch needs _site/ empty; a _site/ that an earlier build "
                               "committed is removed by the commit. The plan shows the build's warnings and the size of the change, and the token covers the tag, the branch's tip, the tree to commit, whether the branch is pushed (an origin remote) and the addresses a push to origin goes to (push URLs, pushInsteadOf included), exactly as git gives them, through a sha256 of them (so /x/site and /x/site.git are two, and so are two addresses that differ only in a query string or after a #); the plan shows them with their credentials left out, a query string as ?REDACTED and what follows a # dropped; a plan made with no origin cannot be applied once origin exists, nor the reverse; "
                               "the apply commits it as 'Site: built from release VERSION' and moves the branch, touching no working tree, and then pushes the site branch to origin (a plain push, no force) once qargi secret-scan passes over what the push sends (from origin's tip of the "
                               "site branch, asked live at every push address when origin pushes elsewhere than it fetches (remote.origin.pushurl, url.X.pushInsteadOf or a second url), else the whole history of the site commit; anything but a pass refuses, exit 1, code push-secret-scan, nothing pushed, the "
                               "commit stays on the local site branch); origin is read again right before the push, and push addresses that are not the approved ones by then get nothing (exit 1, the commit stays on the local site branch). "
                               "The plan says so before the approval. With an origin it first asks origin live for the branch (git ls-remote, at most QARGI_REMOTE_TIMEOUT seconds). "
                               "Once the push has succeeded it writes a release:site line to the ref journal, from the values the push reported, only when origin has one push address and it is the fetch address, which the line names: "
                               "a run prepared before the push then still verifies; with several push addresses or one that is not the fetch address, or a report that does not name the values in full, no line is written and the verb says why, "
                               "and a push that moved nothing needs none; if the journal cannot be written it says that the push could not be journaled, never that it was; "
                               "without an origin the commit is made, nothing is pushed or journaled for origin, and it says so. If the push fails nothing is journaled, the commit stays on the local site branch, "
                               "the verb says so, names the verb again first (it pushes and journals), then the git push command with the warning that a push made by hand is not journaled and a run prepared before it will not verify, and exits 1; run the verb again for a new plan (the token of the plan that was applied is stale once the commit exists) and, the branch being the build of VERSION already but not on origin, "
                               "it pushes that commit and journals the push (nothing new is committed). A push that origin rejected as non-fast-forward (or \"fetch first\") is said to be one, with the advice to fetch and rebase; "
                               "a refusal of another kind (a hook) is shown as it is. Nothing is committed or pushed when the build is already there and every push address of origin has it (each is asked live, not the fetch address; one that lacks it, or that url.*.insteadOf would rewrite once more for the question, is pushed again). "
                               "It is also the step of the cut that finish runs itself (see release finish); under the cut it takes --plan CUT_TOKEN alone, and runs once: a site step that the cut has recorded as done is refused (cut-not-covering, with the recorded result), a failed or pending one is retried, unless the site.json of the site branch (or of origin's, as the last fetch or push left it) records a later release: that retry is refused (cut-not-covering), and the site of VERSION takes its own plan, which says what happens to the site of that release: replaced when the local site branch has it, kept by origin when only origin's branch (as the last fetch or push left it) has it, as the push is then not a fast-forward. A cut that approved the push of the site branch does not record the step done without it: with no origin remote the step stays pending (cut-not-covering before the build, or exit 1 if origin goes away after it), and a release site of its own plan leaves it pending, and says so, when it pushed nothing (approved with no origin: it exits 0) or pushed to other addresses than the cut approved. "
                               "Refused when the branch is checked out somewhere, "
                               "when the tag is missing and when the build reports an error; refused (exit 2) in a member run and when QARGI_NESTED is set."),
                         examples=["qargi release site 0.2.3", "qargi release site 0.2.3 --plan TOKEN --approved \"yes, commit the site\""]),
        },
    },
    "doctor": {
        "summary": "Check this host for what makes qargi fail quietly: logind, the guard, /dev/shm, the tools, the install records, the window table",
        "desc": ("Read-only, and a member may run it (not with --stored). It prints one line per check, `ok|warn|fail|unknown  name: detail`, and after a warning or a failure the indented lines that say what you can do; "
                 "it changes nothing and runs none of the fixes. A check qargi requires that cannot pass is a failure (`fail`: gitleaks missing or too old, or git missing or older than 2.36), and the exit status is then 1 "
                 "whatever the options; otherwise it does not fail on a finding: the exit status is 0, or 1 with --strict when any check warns (2 for a usage error "
                 "or a project that is not stored). A check that cannot be made (no logind, a tool that is missing, no project) says unknown, never warn. The project is the one "
                 "named, else the one in effect; without one the checks that need it say unknown. The checks: "
                 "remove-ipc: the logind setting RemoveIPC (busctl; QARGI_BUSCTL names another program) with the user's linger (loginctl; QARGI_LOGINCTL); with RemoveIPC on and "
                 "no linger, logind removes the user's IPC objects, among them what lives in /dev/shm, when the last session ends, and the warning prints the drop-in "
                 "/etc/systemd/logind.conf.d/remove-ipc.conf (`[Login]`, `RemoveIPC=no`) with `sudo systemctl reload systemd-logind`, or `loginctl enable-linger USER`. "
                 "guard: `qargi` is found on PATH and `qargi __guard` answers as the guard does (it allows a harmless call and refuses git push). "
                 "answers: the stored answers of the project pass qargi project validate; a warning lists up to 10 problems (never a failure). "
                 "members: no member of the project is missing, stale or edited (the states of qargi agent list); a warning gives the qargi agent refresh line of each. "
                 "It is ok only when the list accounts for every member that agents.json records; what it leaves out is unknown. "
                 "instances: no cloud instance of the project has an older prompt than the one rendered now (prompt STALE in qargi instances list), read offline from the hash recorded at the last refresh: the cloud is never asked, "
                 "and an instance with no recorded hash, or whose prompt cannot be rendered now (prompt not compared), is unknown, as not checked. "
                 "In these three rows a file that cannot be read is unknown with the reason, and a name that is not valid is said to be that and stands in no command. "
                 "shm: the free space under /dev/shm (QARGI_RUN_TMP moves it) and the orphaned qargi-run.* directories there, the listing of qargi local clean --orphans; it warns on "
                 "an orphan or on less than 10% free (QARGI_DOCTOR_MIN_FREE moves the limit, in percent). "
                 "window-source: where the context-window table of the project's local runtime comes from (its definition, or the answer lead.context_window, which overrides the "
                 "table: the table gives the API's window, which the product may cap lower on some plans) "
                 "and whether each model id its roles name is in the table, and the model of the lead's own session (the last turn of its transcript, read only) unless the answer is set; an id that is not there warns, since its window is only assumed, "
                 "while a lead model that cannot be determined (no transcript, no counted turn, no model id) is not a warning. "
                 "verify-environment: whether the project declares verify.environment, as 'off' or as 'on' with the version of systemd-run (read with systemd-run --version; nothing is started); "
                 "it warns on a systemd-run that is missing or older than 254 while the declaration is on with the cpu part on (cpu_quota not null), on a declaration that differs from the one accepted for the project or is invalid, "
                 "and on the file of accepted declarations (verify-env.json in the state directory) when it cannot be read. "
                 "user-agents: a user-level agent file of the runtime (the directory its definition's resources.agents.user_dir names) that bears the name of a registered member of "
                 "any project, which qargi's old flat registry left behind: the runtime may load it in a session that has no project agents (a git worktree), so it drifts unseen. A warning names "
                 "the file, says whether it differs from the member file of each project that holds the member (or is equal now), and gives the two ways out as commands: back it up and "
                 "refresh it from the member file, or move it aside. Nothing is written or run. "
                 "tools: flock (the locks of the finishing verbs and the ref journal), timeout (the bound on a question put to a remote) and cmp (review apply) are on PATH; a missing one warns and names what it is for and "
                 "the package that has it (util-linux, coreutils, diffutils; make bootstrap installs them). "
                 "client-version: one row per runtime whose definition declares dispatch.version_argv and the pin dispatch.qualify.client_version (with a project, its enabled local runtimes; without one, every shipped runtime whose command is on PATH). "
                 "With a project, the program its runs start is asked its version: the owner's pin models.runtime_exec.local.RUNTIME, with its script, when there is one (PATH is not searched), else the program the ladder of lib/runtime_exec.py finds on PATH; without a project, the first program PATH names for the command, or the native program that entry launches (no pin is read). "
                 "Only a shipped runtime is asked, bounded at 5 seconds; a library runtime's command runs only at dispatch, so its row is unknown, not asked. VERSION, the second word of the line NAME VERSION, is compared exactly with the pin: "
                 "ok when it is the pin, a warning naming the program, the line and the pin when it is another version, unknown when the line is not NAME VERSION, the client does not answer or, with a project, is not on PATH or cannot be resolved (a pin that cannot be read or whose files changed, or only programs a run passes over). "
                 "It is shown only: a run with another version goes on. "
                 "git: git is on PATH and at least 2.36, the first git with git log --diff-merges=remerge, which the secret scan reads a merge commit "
                 "with; ok with its version, fail when it is missing, older or its version cannot be read, since with an older git every scan of commits fails. "
                 "gitleaks: the secret scanner of qargi secret-scan is on PATH and 8.27.0 or newer, ok with its version (the package manager's when the build prints none, else 'present, "
                 "version unknown', after a probe for what 8.27.0 added); a missing or too old one is fail, never a warning or expected, since a scan that cannot run is a failed check. "
                 "task-check: with a project, whether its task checks (qargi review done) can run here: the sandbox profile task_check.sandbox names is the approved one, its paths exist and bwrap sets it up. "
                 "fail, exit 1, when they cannot: no task branch can then be merged. "
                 "owner-sk: whether the ssh-keygen that verifies the owner's signatures (the first of /usr/bin/ssh-keygen and /bin/ssh-keygen, never one from PATH) verifies a security-key signature: ok with its OpenSSH version "
                 "(read from the ssh next to it) when it verifies a fixed signature of each sk type (sk-ssh-ed25519, sk-ecdsa-sha2-nistp256; tests/fixtures/owner-sig/vectors.json, copied into lib/owner_sig.py) through the verifier "
                 "qargi uses; expected when it verifies neither or one of them (OpenSSH 8.2 or newer verifies sk signatures; an owner key of that type is refused there, a known limit of the host and no warning), "
                 "a warning when the ssh-keygen found is not root's, unknown when there is none. "
                 "managed-hooks: whether a setting lets only managed hooks run, or none, so that the hook in a member's own file does not (one row per runtime that has such hooks; its definition names the places and the keys): "
                 "a warning with what to do when one does, unknown when a place cannot be read or is not looked at, ok with the places looked at. While it is not ok no row says strong for that runtime. "
                 "member-runs: printed only for a runtime whose definition does not say where its hook names the agent of a call, as a warning: two members of one role there can reach each other's run. "
                 "member-sandbox-checkouts: printed only when a registered checkout is not a directory, cannot be resolved, is not an absolute path or is the filesystem root, as fail: it names the project and the setting (repo.path or worktrees.root), or the open run, "
                 "and what is wrong with the path, never the path itself, and for a path that cannot be resolved the fix offers to make it reachable again; it does not cover a checkout that contains a run's directories or TMP; unknown when the registered checkouts cannot be read. "
                 "install: the install records of install.sh (install.d, install.json), read only: the installed tool with its source and version and every runtime installed for the user and in a project; "
                 "it warns on a recorded link or copy that is missing, dangling or now points elsewhere, on a recorded version other than the tool's VERSION, on a record that cannot be read, on a record that lacks the tool "
                 "(install.json without a tool_root, or runtimes recorded with no install.json) or its runtimes (install.json names the tool but no user runtime is in install.d), not counting a command installed without skills, and on a leftover "
                 "install.manifest or project-N.manifest from 0.3.1 or earlier, which is no longer read and can be removed by hand after checking install.d (unknown when nothing is installed). "
                 "project-env: the last qargi env check recorded for the project in state/env/PROJECT.json, as 'last env check VERDICT at TIME' (a warning when the verdict is not ENV OK; "
                 "unknown, 'never run', when none was recorded). It only reads that record and never runs the project's code: qargi env check is what runs the project's doctor and records the result. "
                 "--json prints {project, checks: [{name, status, detail, fix}], warnings, failures, strict, exit}. "
                 "With --stored it checks every stored project and nothing of the host: the rows answers, members and instances of each, sorted by project, from one qargi agent list, one qargi instances list and one "
                 "qargi project validate for each project (at most 4 at once), offline. With --json each check then has a project key and the document has \"stored\": true. It takes no project and no --managed, and in a member's run it is refused "
                 "(member-lead-verb, exit 2) before anything is read. One more line, unknown, names the projects that have members or instances and no stored answers. The end of qargi upgrade prints it. "
                 "With --managed it makes none of these checks and checks instead, inside the environment it runs in, that nothing of the forbidden list of a managed lead is reachable "
                 "(the section forbidden of qargi paths --json, the conditions of the lead seat's R101): one line per id, ok or fail, a failure naming the check of R101 it makes "
                 "(authority-store: a stat of the authority store where the authority side resolves it fails; credentials-directory: a stat of CONF/credentials fails; owner-keys: no file of ~/.ssh "
                 "or a directory below it is readable except NAME.pub, known_hosts*, config, authorized_keys and allowed_signers. IdentityFile must name no readable private key elsewhere. "
                 "Both IdentityFile and IdentityAgent are checked in ~/.ssh/config, /etc/ssh/ssh_config and files selected by Include (including matching ssh_config.d files). "
                 "An unreadable configuration or unresolved directive fails the affected checks. A link to a searchable or lead-owned directory below ~/.ssh also fails the key checks. "
                 "A key, device or socket check fails if it needs a directory listing it cannot obtain or cannot search a directory the lead owns. "
                 "security-key-device: no hidraw device and no file of /dev/bus/usb can be read. "
                 "agent-sockets: SSH_AUTH_SOCK, GPG_AGENT_INFO and DBUS_SESSION_BUS_ADDRESS are unset. No socket named by IdentityAgent or checked under ~/.gnupg or /run/user "
                 "accepts a connection, including the keyring's control and pkcs11 sockets, the D-Bus session bus and the gpg agent sockets of other homes (gnupg/d.*/). "
                 "broker-key-agent: no reachable ssh agent offers a key listed by the projection, the owner signers file, CHECK_RECORD_TRUST/allowed_signers or "
                 ".check-record/allowed_signers in the repository's work tree, HEAD, local branch tips and their first parents. A trust set that cannot be read or is too large fails the check. "
                 "push-credentials: no git credentials file or ~/.netrc is readable and no socket of git's credential cache accepts a connection. "
                 "GIT_ASKPASS, GIT_SSH, GIT_SSH_COMMAND, GIT_SSL_KEY, GIT_SSL_CERT, GIT_PROXY_SSL_KEY and SSH_ASKPASS are unset. "
                 "http_proxy, https_proxy and all_proxy and their uppercase forms carry no user information. Git's configuration names no credential helper, askpass or ssh command, "
                 "sets no http.extraheader, http.cookiefile, http.sslkey, http.sslcert or http.proxysslkey (including per-address settings) and holds no credential in the user information "
                 "of a remote's url, pushurl or proxy, of http.proxy or http.*.proxy, or of a url.*.insteadof rewrite. Only the setting name is reported. hosting-login: no login file of gh, glab or tea "
                 "is readable and no token variable is set; cloud-keys: the directory of the cloud client's logins cannot be read; trusted-signing-keys, R101 check 4: no private key the lead can read has "
                 "its public half in one of those trust sets, none lacks the public half NAME.pub it is compared by, none is a marshal key (named marshal_* or listed in a marshal signers file of the state, *.signers or *.suite-signers) and a grantee key lies "
                 "in the credentials of the state root; owner-signers-writable: the owner signers file is /etc/qargi/owner_signers, it and every directory above it owned by root "
                 "and not writable by group or others, and the fallback file of the qargi home fails). An id whose places cannot be resolved here (no default of the authority store: "
                 "set QARGI_AUTH; no home; no project, so no repository whose .check-record/allowed_signers is a trust set; a seat's projection that cannot be read; a runtime "
                 "definition that does not load; git that does not run, whose git config exits other than 0 or 1, or that does not read the project's repository, as for a "
                 "repository of another owner without safe.directory, whose configuration git would skip) fails with 'not checked:' and what to set, and never passes on nothing tested. It never reads the content of a credential file: a file is tested for existence "
                 "and readability only, and an agent is asked for its public keys. The exit status is 1 when any id fails, and the last line names each failing id. Under --managed the "
                 "setup creates nothing, and when instances.json or agents.json of the configuration or sessions.json of the state is missing the command refuses, exit 1, naming them, "
                 "before any check: a sandbox has to provide them before the configuration is bound read only. With --json it prints {project, managed, checks: [{name, status, detail, fix, "
                 "qualification}], failing, warnings, failures, strict, exit}."),
        "scripts": ["doctor.py", "orphans.sh"],
        "usage": [("PROJECT", "project", True)],
        "opts": [PROJECT_OPT, opt("--strict", "exit 1 when any check warns too (without it only a failure exits 1)"), opt("--json", "print the checks as JSON"),
                 opt("--stored", "check every stored project and nothing of the host: the answers, the members and the cloud instances' prompts, offline; for the lead (refused in a member run)"),
                 opt("--managed", "check the forbidden list of a managed lead (qargi paths) in this environment instead of the host checks; exit 1 when any of it is reachable")],
        "examples": ["qargi doctor", "qargi doctor acme --strict", "qargi doctor --stored", "QARGI_RUN_TMP=/dev/shm qargi doctor --json", "qargi doctor --managed --project acme"],
    },
    "paths": {
        "summary": "Print what qargi reads, writes and runs for a project, and the network it contacts, for a sandbox profile",
        "desc": ("Read-only, and a member may run it: it writes nothing and contacts nothing. It prints one document of the kind qargi-paths (qargi help json qargi-paths; "
                 "lib/kinds/qargi-paths.json, a draft): the roots (QARGI_HOME, TOOL, REPO, WORK, TMP, SYSTEM), one entry per path qargi reads, writes or executes, with its "
                 "access (read, write, read-0600, execute), whether the sandbox must provide it, the directory entry it lies within and the verbs of the owner's class that "
                 "write it; the programs qargi starts and where they resolve; the network destinations; and the forbidden list that qargi doctor --managed checks. Every entry "
                 "comes from the code's own resolution of the directories (the configuration bound file by file, never as one directory and never its credentials directory; "
                 "the state; the runtime's links in the work tree; the memory link). Without --project the document has no repository, work tree or network entry. A project "
                 "whose answers hold the seat marker marshal.seat is seated: the document then has the assignment and projection directories, the mirror the seat's assignment "
                 "names and the spool, and no network entry, since a managed lead fetches from the mirror; a project without a seat has at most the one https remote of the "
                 "origin's fetch URL, read only and with no credential. A marker that is present and invalid, or an assignment that names no mirror, is refused (exit 1); "
                 "the document is validated against the kind before it is printed (exit 70 when it does not). Without --json it prints the same data as text. "
                 "docs/reference/managed-lead-paths.md describes it."),
        "scripts": ["paths_doc.py"],
        "opts": [opt("--project", "the stored project the repository, work tree, seat and network entries are those of (it is not inferred from the current directory)", "PROJECT", "project"),
                 opt("--json", "print the document of the kind qargi-paths on standard output")],
        "examples": ["qargi paths --json --project acme", "qargi paths"],
    },
    "env": {
        "summary": "What a repository declares about its development environment",
        "desc": ("qargi defines no file for this. A project declares its environment with a section of AGENTS.md (or README.md) headed "
                 "Development environment, Environment or Setup, the version pins in the standard files, and two runnable targets: bootstrap "
                 "(install or update, idempotent) and doctor (check only). qargi reads them; see qargi help environment."),
        "scripts": ["env.py", "env_check.py", "env_apply.py"],
        "verbs": {
            "show": verb("Print what was found (section, pins, submodules, runner, targets) and the commands in effect", [],
                         [PROJECT_OPT, opt("--repo", "the repository directory (default: the project's repo.path, else the repository around here)", "DIR", "dir"),
                          opt("--json", "print the result as JSON")],
                         desc=("Read-only, and a member may run it. Nothing is executed: make, just, task and mise are never run, their files are read as text "
                               "(at most 1 MB each; a symbolic link that leaves the repository is refused). The commands are derived from the targets "
                               "(make bootstrap, make -n bootstrap, make doctor) and replaced by the project's answers env.doctor_command, "
                               "env.bootstrap_command and env.dry_run_command; env.known_failures lists doctor lines accepted on this host. Each line says where it came from."),
                         examples=["qargi env show", "qargi env show --project acme --json", "qargi project set acme env.doctor_command 'make doctor'"]),
            "check": verb("Run the project's doctor, add the qargi layer (links, members, packs, memory) and print ENV OK or ENV INCOMPLETE", [],
                          [PROJECT_OPT, opt("--repo", "the repository directory (default: the project's repo.path, else the repository around here)", "DIR", "dir"),
                           opt("--timeout", "seconds the doctor may run (default 300, at most 3600)", "SECONDS"), opt("--json", "print the result as JSON")],
                          desc=("A member may run it. It RUNS THE PROJECT'S CODE: the doctor command (env.doctor_command, else the doctor or check target) is run once, "
                                "without a shell, in the repository, with standard input closed and a minimal environment, so the repository is as trusted as it is for "
                                "test_command. Its lines are read: one that begins with missing, fail, error, not ok, stale, [x] or a cross mark, or ends with missing, "
                                "not found or not installed, is a missing item; one that begins with expected or contains an env.known_failures entry is expected "
                                "and not red; a non-zero exit with no such line is one missing item. With no doctor command a built-in minimum runs: submodules "
                                "initialised, tags present when the repository has a remote and releases, and every tool a pin file names found on PATH, answering "
                                "--version and matching the pin's major.minor (this runs TOOL --version). For a stored project it then checks the tools the roles declare (roles.ROLE.tools): "
                                "a go tool or a binary that is not installed, is another version (go version -m) or another file (sha256) or sits in a directory PATH lacks, and a declared "
                                "submodule that is not initialised or at another commit, are missing items. It adds, read-only, whether the checkout "
                                "loads the project's skills, agents and memory, whether the members are current (STALE, DRIFT), packs check and memory check. "
                                "The last line is ENV OK or ENV INCOMPLETE: N missing (...); exit status 0, 1 or 2 (usage, no such project, no repository). "
                                "The verdict, HEAD, time and commands are recorded under check in state/env/PROJECT.json (mode 600, the other keys are kept); no command output is. "
                                "qargi doctor PROJECT shows that record as its project-env line (it reads it and runs nothing of the project's)."),
                          examples=["qargi env check", "qargi env check --project acme --timeout 60", "qargi env check --repo ~/src/acme --json"]),
            "plan": verb("Run the dry run of the bootstrap, show it grouped by privilege, print a plan token (the lead's; runs project code)", [],
                         [PROJECT_OPT, opt("--repo", "the repository directory (default: the project's repo.path, else the repository around here)", "DIR", "dir"),
                          opt("--approve-exec", "the executable of the dry-run command (make for make -n bootstrap); without it nothing is run and the exit status is 2", "NAME")],
                         desc=("A dry run is not harmless: make -n still expands $(shell ...) and runs recipe lines marked + or holding $(MAKE), and the dry run "
                               "of the other runners evaluates project code too. So the plan itself runs project code, and needs --approve-exec naming the "
                               "executable; read the project's files first. The command runs without a shell, in the repository, with standard input from /dev/null, "
                               "a minimal environment (PATH with absolute entries, HOME, USER, LOGNAME, LANG, LC_ALL, LC_CTYPE, TERM, TZ, TMPDIR) and a limit of "
                               "QARGI_ENV_TIMEOUT seconds (default 120). Its output is shown line by line, the privileged lines (a command in the line is sudo, doas, "
                               "pkexec, su or run0) apart from the others, then the executables seen in the lines. Lines and executables are read from the text, "
                               "best effort: a recipe can run more than its dry run shows. Then the tools the roles declare (roles.ROLE.tools), each with its state here "
                               "(ok, missing, wrong, path: in a directory PATH lacks); apply installs the go tools and binaries that are missing or wrong, so the token line "
                               "names go in --approve-exec when a go tool is among them. The plan token is a hash over the output, the commands, the tools, the repository "
                               "and its HEAD, and the host name. A member's guard refuses it."),
                         examples=["qargi env plan --approve-exec make", "qargi env plan --project acme --approve-exec make"]),
            "apply": verb("Run the bootstrap command once, for a plan you showed (the lead's)", [],
                          [PROJECT_OPT, opt("--repo", "the repository directory (default: the project's repo.path, else the repository around here)", "DIR", "dir"),
                           PLAN, APPROVED,
                           opt("--approve-exec", "name the executables of the dry-run and the bootstrap commands, and go when the plan installs a go tool, separated by commas (others the plan listed may be added)", "NAMES"),
                           opt("--allow-root", "allow a plan that has privileged lines (sudo, doas, ...)")],
                          desc=("Runs the dry run again (project code, as plan does) and refuses when its token is not --plan, when --approve-exec does not name the two "
                                "executables, and when the plan has privileged lines and --allow-root is not given. Then the bootstrap command runs once, without a "
                                "shell, with the minimal environment of plan and with standard input, output and error inherited, so sudo can ask on your terminal: run "
                                "it in a terminal you are at. No password is read or kept. Apply writes two lines to the audit log (start and result, with your words), "
                                "then installs the declared tools the plan showed as missing or wrong: go install NAME@VERSION for a go tool, and for a binary the file at its URL, downloaded to a temporary name, "
                                "kept only when its sha256 is the declared one, made executable and moved to ~/.local/bin/NAME (a failed tool is named, the others still run, exit 1). "
                                "It records the run in ~/.qargi/state/env/NAME.json (mode 600) and then runs qargi env check (the project's doctor), whose verdict ends the output and whose exit status is the verb's. QARGI_DRY_RUN stops it "
                                "after the checks, before the bootstrap runs. A member's guard refuses it."),
                          examples=["qargi env apply --plan 0123456789ab --approved \"install the tools\" --approve-exec make,go",
                                    "qargi env apply --plan 0123456789ab --approved \"go\" --approve-exec make,pacman --allow-root"]),
        },
    },
    "provision": {
        "summary": "Create the cloud agent, deployment and environment of an instance",
        "desc": ("Renders the agent, the shared environment, the memory stores it attaches and a manual-run deployment, "
                 "shows the plan, and creates them only with your go-ahead. Names follow qargi help naming. Provision the "
                 "role agents first; the lead (PROJECT-lead) needs them to exist. When the project's repository is on this host and declares a bootstrap "
                 "command, plan also prints it as suggested text for the environment's setup script; it is only printed, never run."),
        "scripts": ["provision.sh"],
        "verbs": {
            "plan": verb("Render the files and print the plan (changes nothing)", [("NAME", "instance", True)],
                         [opt("--project", "the project, instead of NAME", "PROJECT", "project"), opt("--role", "the role, or a base (worker, reviewer); default build", "ROLE", ROLES + ("worker", "reviewer")),
                          opt("--model", "model id, overriding the project's answers", "MODEL", "model"), opt("--effort", "effort level", "LEVEL", EFFORTS),
                          opt("--apt", "extra packages for the shared environment, space separated", "PACKAGES"),
                          opt("--networking", "the sandbox's network access", "MODE", ("unrestricted", "limited")),
                          opt("--budget", "spend ceiling of the deployment, in cents", "CENTS", "cents"),
                          opt("--memory-store", "attach this memory store instead of the project's", "ID", "store"),
                          opt("--reference-store", "attach this reference store", "ID", "store"),
                          opt("--force", "overwrite what changed on the server outside this config since the last apply (ant apply --force); the plan token covers it, so give it to plan and to apply")],
                         examples=["qargi provision plan acme-write"]),
            "apply": verb("Create the resources of an approved plan", [("NAME", "instance", True)],
                          [ASKED, PLAN, APPROVED, opt("--project", "the project, instead of NAME", "PROJECT", "project"), opt("--role", "the role, or a base (worker, reviewer)", "ROLE", ROLES + ("worker", "reviewer")), opt("--force", "overwrite what changed on the server outside this config since the last apply (ant apply --force); the plan token covers it, so give it to plan and to apply")],
                          desc="Brings new memory stores to the canon, seeds the roles, records the ids and registers the instance."),
            "add-reference": verb("Create and attach a reference store to an existing instance", [("NAME", "instance")], [ASKED, APPROVED]),
        },
    },
    "instances": {
        "summary": "Register, inspect and manage agent instances",
        "desc": ("An instance is <project>-<role>, for example acme-build, or the lead acme-lead. The registry records where it "
                 "runs and which resources it uses. Cloud operations follow the request and approval requirements documented by each verb."),
        "scripts": ["registry.sh"],
        "verbs": {
            "init": verb("Register an instance", [],
                         [opt("--location", "where it runs", "WHERE", ("cloud", "local")), opt("--deployment", "an existing cloud deployment", "ID", "deployment"),
                          opt("--agent", "a local subagent definition file", "FILE", "file"), opt("--name", "the instance name", "NAME"),
                          opt("--provision", "create new resources through provision"), opt("--model", "model id", "MODEL", "model"),
                          opt("--effort", "effort level", "LEVEL", EFFORTS), opt("--budget", "spend ceiling in cents", "CENTS", "cents"),
                          opt("--apt", "packages for a provisioned environment", "PACKAGES"),
                          opt("--networking", "network access", "MODE", ("unrestricted", "limited")),
                          opt("--no-session", "do not start a standby session"), ASKED, PLAN, APPROVED],
                         desc="Usually you provision (qargi provision) and the instance is registered for you.",
                         examples=["qargi instances init --location local --agent ./agent.md --name acme-build"]),
            "list": verb("List the instances (a cloud one is marked `prompt STALE` when its prompt is out of date and `prompt not compared` when that is not known) and their active sessions", [], [opt("--reconcile", "flag live sessions the tracker does not know")]),
            "show": verb("Show an instance and what is stale or misnamed", [("NAME", "instance")], [opt("--reconcile", "also flag untracked live sessions")]),
            "remove": verb("Forget an instance (the registry entry only)", [("NAME", "instance")], desc="Refused while it has open sessions."),
            "budget": verb("Change the spend ceiling of the instance's deployment", [("NAME", "instance:cloud"), ("CENTS", "cents")], [ASKED, opt("--session", "also change this running session", "SID", "session:active")]),
            "refresh-prompt": verb("Rebuild the agent's system prompt from the current contract", [("NAME", "instance")], [opt("--if-stale", "do nothing, and say so, when the prompt rendered now has the hash recorded at the last refresh (no cloud call)"), ASKED, PLAN, APPROVED],
                                   desc=("Prints what changes, then creates a new agent version and re-points the deployment. The hash of the prompt (and of the "
                                         "skill in it) is recorded when an agent is provisioned or refreshed; instances list marks a changed one with STALE and "
                                         "instances show says which part changed. An instance with no recorded hash is unknown, not stale.")),
            "normalize": verb("Rename the instance's cloud resources to the naming convention", [("NAME", "instance")], [ASKED, PLAN, APPROVED]),
        },
    },
    "skill": {
        "summary": "Create or import skills and attach them by scope",
        "desc": ("Skills and tools share one library with globally unique names; a link attaches one at a scope: user (every project "
                 "and role), user-role, project, or project-role. Imported content is shown, hashed and approved before it is stored, and "
                 "any later change is drift until you seal it again. Only you, with the person present, change a skill: a local member's "
                 "guard refuses the verbs new, import, seal, update, remove, link, unlink, accept, unaccept, enable and disable, and writes in the pack library, "
                 "and QARGI_NESTED does not stand in for the plan token of import, seal and update; the verbs that change the library refuse a member's run themselves too (member-lead-verb, exit 2), on every runtime, "
                 "guard hook or not. A pack imported from a git repository or a directory keeps its origin (qargi skill show NAME), which qargi skill update follows and qargi packs outdated reports on. The review of a skill fails it when its name or "
                 "description (the SKILL.md front matter) holds an XML-like tag, a < followed by a letter or /, or when its name holds a word "
                 "the cloud skills API reserves (the rules are the data of packs/skill-rules.json): the API refuses such a skill with a 400 at the upload. A skill pack must have exactly one SKILL.md at its top level. Another below it or a case variant beside it is refused (skill-md-nested), regardless of letter case."),
        "scripts": ["packs.sh"],
        "verbs": "PACK",
    },
    "tool": {
        "summary": "Create or import tools (MCP servers with an allowlist) and attach them by scope",
        "desc": ("A tool is an MCP server with an explicit list of allowed tools and a permission policy for each: always_allow, always_ask or auto. "
                 "The tools are named as the server names them: letters, digits and _ . - / (platform.list_items, repo/push). A write-like tool "
                 "cannot run unattended (always_allow or auto) unless the pack is marked write_ok. A tool is write-like when a word of its name "
                 "starts with create, update, delete, remove, post, push, write, merge, send, set, add, edit, close or comment, however the name is "
                 "spelled: the words are cut at every character that is not a letter and at a camelCase boundary (delete_item, "
                 "platform.delete_knowledge, repo/push, issue-close, deleteItem). A write word inside a word does not count (offset), nor do the "
                 "words settings, setting, address, addresses, postal, postcode, postcodes, additional and closest. With the server's own tool "
                 "listing (tool import or tool seal with --tool-list FILE) a tool it does not mark readOnlyHint true cannot run unattended either. "
                 "A member is given the MCP tools of the tool packs that reach its roles (qargi agent refresh after a link, an unlink or a seal), "
                 "under the names the runtime gives them, and its guard judges every call of one: a tool of no pack linked to the role, a tool "
                 "of a pack that changed since its approval and an always_ask tool are refused, and a read-only run calls only declared reads "
                 "(always_allow, a name that is not write-like, and readOnlyHint true where a listing was recorded). "
                 "Everything else works as for skills (qargi help skill)."),
        "scripts": ["packs.sh"],
        "verbs": "PACK",
    },
    "packs": {
        "summary": "Render, load or apply the skills and tools a role gets",
        "scripts": ["packs.sh"],
        "verbs": {
            "member-skills": verb("Opt in to canonical role-specific member skill snapshots", [("PROJECT", "project")],
                                  [opt("--enable", "enable snapshots"), opt("--disable", "disable snapshots without loading new content"), PLAN, APPROVED],
                                  desc=("Absent packs.member_skills is off. With neither choice, show status read-only; --enable and --disable are mutually exclusive. Changes need the recomputed plan token and approval and refuse member callers. "
                                        "The enable plan inventories currently dispatchable known work roles, including library roles without project entries, with canonical names and approval hashes. Invalid or unavailable role metadata is distinguished. The recomputed plan binds that inventory, project, old/new booleans, runtime composition, links, exclusions and bounded file identities; future roles use ordinary authorized prepare and current qualification. "
                                        "Delivery requires the project's own command runtime, dispatch.home.skills_dir and a verified yes or partial skills claim. The skills claim of a runtime's definition names what is qualified and with which client version (qargi provider show NAME --json). Interactive lead loading and Desktop sessions of codex remain unqualified. Prepare freezes a private role-specific snapshot, including an empty one. "
                                        "Four canonical scopes reach matching roles; broad user/project links reach each role, role-specific lead links stay out. Raw installed/checkout skills and rendered unions never select snapshots. "
                                        "Before launch, content/approval, relevant selection, opt-in or runtime drift requires re-prepare. After native begin, delivery populates private staging through descriptors and publishes by identity-checked atomic no-replace rename; run and private state must share a filesystem. Cleanup requires recorded group quiescence and validates staged identity before one-filesystem deletion. Absent delivery under its matched original parent can retire state after begin; dry-run never recovers it. Replacements preserve data/evidence and refuse without adoption. Interrupted cleanup can resume on normal --again. This cooperative Linux/OS boundary trusts controller-only private state and excludes escaped groups, arbitrary hostile same-user/root mutation and inode reuse as an independent identity proof. Save/verify validate frozen manifest identity, bytes, modes and generation independently of current configuration/review, granting no launch permission. "
                                        "MCP authority stays unchanged. A client can independently discover committed checkout skills or read other files under its qualified contract; pack prose grants no permission. "
                                        "Validate linked names and skill count before body reads; accumulate cross-pack entry and byte limits during collection. Incompatible packs contribute bounded compatibility facts, no delivered bytes, and need no approval or body review until included. Bounds: 64 skills, 4096 entries, 2,000,000 bytes/file, 16 MiB total and 1 MiB manifest; canonical per-pack review limits also apply.")),
            "render": verb("Write what a role gets into a directory (used by provisioning)", [("PROJECT", "project"), ("ROLE", "role"), ("OUTDIR", "dir")]),
            "load": verb("Show what a role has enabled, or print one pack's text", [("[PACK]", "pack")], [opt("--role", "the role whose packs (required)", "ROLE", ROLES), opt("--project", "the project (default: inferred from here)", "PROJECT", "project")],
                         desc=("Evaluated from the links when called, so enabling or disabling a pack takes effect at once. Refuses a pack that fails its review or "
                               "changed since it was approved. Not read-only: it reads each pack through its verified generation in STATE/packs/verified, which it "
                               "writes and names for the files beside a skill, and it refuses a member's run.")),
            "apply": verb("Update an existing cloud agent, or render for a local runtime", [("INSTANCE|PROJECT", "instance")], [TARGET, ASKED, PLAN, APPROVED],
                          desc=("Without --target (or with managed-agents) this updates the existing cloud agent INSTANCE with its skills and tools; "
                                "the lead's GitHub tool arrives this way when the project grants a cloud push. It needs --asked, and always needs --plan "
                                "(QARGI_NESTED does not skip it); a local member's guard refuses it. Once the agent took them it writes the apply record "
                                "$QARGI_STATE/packs/applied/INSTANCE.json (mode 600): the project, the role, the deployment, the agent and the version the deployment was read back to pin, "
                                "and each pack it gave with the approved hash it was rendered from, which qargi capability close reads for the delivery of the cloud surface. It is "
                                "written under the instance's lock through a temporary file of its own; a version not read back, or a write that fails, removes the record that was there before.\n"
                                "With --target claude-code it takes PROJECT instead of INSTANCE and needs no --asked. Any eligible local target works the same way: TARGET is session.render_target in the existing provider registry. "
                                "The member runtime resolves its own target directly; a secondary target must identify exactly one local runtime with a valid sealed definition, "
                                "verified skills capability and project skills layout. Inapplicable project extensions refuse a secondary target. No member runtime or profile changes. "
                                "Without --approved it prints a plan token. With --plan and --approved it renders compatible enabled packs into $QARGI_STATE/render/PROJECT/RUNTIME (claude-code for this target), "
                                "replacing that runtime's render atomically. Renders live side by side; their skills, MCP and settings paths come from provider resources. "
                                "The plan names project, runtime, target, selected resources and included/skipped packs, and prints the definition's launch line when available. "
                                "For this example the launch line is `claude --add-dir ...` with MCP/settings flags when needed. "
                                "Skills render under .claude/skills in this example; the definition chooses all resource paths. "
                                "Role scoping is advisory: skills include the member-role union and lead-only instructions; MCP permissions retain the member-role union without lead. "
                                "Every included skill needs a present canonical library approval matching its content hash, including lead-only skills on every local target. Passing review or approving this render cannot replace that prior approval; refusal preserves the live render. "
                                "Rendered resources go to the selected runtime's state tree. Member write protections depend on the runtime's qualified sandbox and guard coverage.\n"
                                "The plan refuses, naming the pack and writing nothing, a skill whose SKILL.md name differs from the pack name, whose "
                                "front matter is not closed or has more than one name key; a skill and a tool with the same name; and a tool allowlist "
                                "name outside letters, digits, _, . and -. Each plan stages into its own hidden directory and a lock serializes "
                                "concurrent applies; the second refuses if the render changed meanwhile. The swap installs only the tree the token "
                                "approved; the manifest and token bind project, runtime, target, composed definition and file modes. A foreign manifest refuses replacement. "
                                "Metadata without runtime identity is supported conservatively only for the member runtime; a fresh plan upgrades that metadata.")),
            "seed": verb("Add or update the baseline packs shipped with qargi in your library", [],
                         [opt("--install", "only add the packs the library lacks, without a token (install.sh --user runs this)"), PLAN, APPROVED],
                         desc=("qargi ships a few packs (packs/ in its tree). Seeding stores them in your library. Without --approved it prints one line per pack "
                               "(add, update, current or kept) and a plan token. A pack you edited and sealed, or one of your own with the same name, is kept and "
                               "never overwritten; an untouched shipped copy is updated when qargi ships a newer text. Seeding never links a pack: nothing "
                               "reaches a project or an agent until you link it.")),
            "outdated": verb("Report whether the packs are behind their origin", [("PROJECT", "project", True)],
                             [opt("--online", "ask each confirmed git origin for its ref, and read again the registry entry of each tool imported with --registry-entry (audited; the lead's: a member's run and the guard "
                                  "refuse it); without it nothing leaves the host and the last answer is shown"),
                              opt("--json", "print the packs as one document of kind qargi-packs-outdated: for each pack its name, kind and state, and the age of the oldest observation shown")],
                             desc=("Without PROJECT every pack of the library is reported, with it only the packs linked to a role of that project. Each pack is current, behind (the origin holds another commit than the pack's), ref gone (the "
                                   "origin no longer holds the ref), origin unreachable, origin refused, local fork (its files differ from the ones fetched at the origin), drift (its content differs from its approval), origin unknown "
                                   "(a record made before origins were recorded: qargi skill update NAME --set-origin binds it), restored (a record that came back through qargi import, "
                                   "its origin a hint only and never asked, also with --online, until --set-origin confirms one), not checked (no online check has run, the origin changed since it did, or the research budget of that check ran out before its registry entry), or has an origin with nothing "
                                   "to fetch again (created here, copied from a directory, authored from a run, shipped with qargi). Offline, the last online observation is shown with its own age, and only while the pack's origin "
                                   "is still the one it was made of; it is kept in STATE/packs/origin-check.json. With --online each confirmed git origin is asked with git ls-remote (the confined acquisition: https only, public "
                                   "addresses, nothing fetched), the observations are stored and one audit line (packs-outdated) is written. The registry origin of a tool imported with --registry-entry ID is "
                                   "checked too: its entry is read again through the one fetcher of research (lib/research.py, audited) and the digest of its identity compared with the one the record holds; it is "
                                   "current, behind (with the version the registry gives now; qargi tool update NAME --online takes it), ref gone (the registry no longer lists the entry), origin unreachable "
                                   "or origin refused. All the registry entries of one run share one research budget of 25 requests, 8 MB and 90 seconds: an entry it does not reach is "
                                   "not checked, with the reason research-budget. Exit 0, 1 when a pack is behind, 3 when an origin could not be reached."),
                             examples=["qargi packs outdated", "qargi packs outdated acme --online"]),
            "manifest": verb("Print each pack's files, hashes, origin and approval (read only)", [("PROJECT", "project", True), ("ROLE", "role", True)],
                             [opt("--all", "every pack of the library (the same as no PROJECT and ROLE)"),
                              opt("--json", "print the manifest as one document of kind qargi-pack-manifest")],
                             desc=("The pack-manifest record, for a person or a program that has to know exactly what a pack holds before it trusts it or delivers it elsewhere. Without arguments, or with --all, it covers every pack of the library; "
                                   "with PROJECT ROLE it covers the packs the role gets (the ones qargi skill|tool effective print). For each pack it prints the name, the kind (skill or tool), compatible_providers, the content hash that approval stores (16 hex digits), "
                                   "manifest_sha256 (with manifest_rule), content_sha256, the files, the origin the record names (null for none) and the approval as qargi skill|tool check reports it: approved, drift (the content is not the approved content) or unapproved (no approval recorded), or unverified when the content hash cannot be computed from what was read. "
                                   "manifest_sha256 is the SHA-256 of the manifest of the shared rule skill-manifest/1 (manifest_rule): the lines `path TAB sha256 TAB exec LF`, one for each file, sorted by the bytes of its path, "
                                   "exec being 1 when the owner's execute bit of the file's mode is set and 0 when it is not; a path is printable ASCII (0x20 to 0x7e) without a double quote, backslash, <, > or &, relative, with no empty, . or .. part, at most 32 parts, "
                                   "and no two names (a path, or a directory name above it) differ only by ASCII case, and none is both a file and a directory. A file that breaks that is refused (non-ascii, bad-char, bad-path, too-deep, file-dir-conflict, case-collision), an empty pack is refused (empty-pack), and a pack with any refused entry, of any reason, has manifest_sha256 null. "
                                   "content_sha256, superseded by manifest_sha256 and kept unchanged for one release, is the SHA-256 of the lines `<exec bit> <sha256 of the file> <path>`, one for each regular file, sorted by the bytes of its path, each ended by a newline: the exec bit is 1 when the file's mode has an execute bit and 0 when it has none, "
                                   "the path is relative to the pack and its top-level .pack.json (the record) is left out; for a tool pack its one file is its JSON file. Each file has its path, SHA-256, exec bit and size. "
                                   "Each pack is read once, as bytes, through directory descriptors, and the files, content_sha256 and the approval come from that one reading (a file that changes while it is read is refused as changed); nothing is followed: a symbolic link and a file that is no regular file are listed as refused entries (with the reason) and no line of the hash, so a pack with a refused file is not described whole by its hash. "
                                   "A file or the record with a second name (a hard link) is refused and not read, and an empty directory is listed as refused (empty-dir): a supervisor rejects a pack that has any refused entry. "
                                   "It prints no file content, no credential and no path outside the library (the origin only the fields of its type that an import's validators take, compatible_providers only a valid declaration; file names are printed, so a name is no place for a secret), writes nothing (no plan, no audit line, no lock, no stored file) and works offline. A member may run it. A linked pack the library does not hold is listed as missing. Exit 0 whatever the approvals say; "
                                   "exit 1, with no document, when the library (or its skills or tools directory), links.json or the project's answers are there but cannot be read as qargi writes them: "
                                   "only an absent or empty library is an empty manifest.\n"
                                   "exec_bound says whether the approval covers which files are executable (an approval made before the bit was bound does not): deliver an executable file only when it does. "
                                   "The text form is one line for each pack (kind, name, approval, content sha256, hash, whether the exec bits are bound, compatible providers, origin and file count) followed by one line for each of its files. --json prints the document of kind qargi-pack-manifest (qargi help json qargi-pack-manifest)."),
                             examples=["qargi packs manifest", "qargi packs manifest acme build --json"]),
            "check": verb("Check a render for drift, or list what the runtimes read in the checkout (read only)", [("PROJECT", "project")],
                          [TARGET, opt("--archive-unmanaged", "without --target: plan moving the untracked, unmanaged files of the listing to STATE/backups/checkout/PROJECT/DATE/ (what is tracked is never moved); with --plan and --approved move them and record the move"),
                           opt("--json", "without --target and --archive-unmanaged: print the listing as one document of kind qargi-checkout-inventory on standard output (with either option the call is the render check or the archive plan, whose text and plan token --json wraps)"),
                           PLAN, APPROVED],
                          desc=("Without --target it prints the places the project's runtimes read in its checkout and what each file found there is (tracked, "
                                "managed, accepted or unmanaged), reads only and exits 0, whether or not a runtime's skills claim is verified; a link that leads outside the checkout is reported and not followed. "
                                "--archive-unmanaged plans moving the untracked, unmanaged paths to STATE/backups/checkout/PROJECT/DATE/ and prints the list with a plan token (nothing to move prints no token); "
                                "with --plan and --approved (the owner's words, after reading the list) it moves them and records the move. It is the lead's: a member's run and the guard refuse it. "
                                "With --target claude-code for that runtime, or another eligible local target selected as for apply, it checks that render: it writes nothing and exits 1 on any finding: library drift (a pack changed or failed review since it "
                                "was rendered), rendered tampering (a file differs from the manifest, or an extra or missing file), enablement drift (a pack "
                                "enabled or disabled, or its roles changed, since the render), shadowing of a rendered skill by ~/.claude/skills or by the "
                                "checkout's .claude/skills (another runtime uses the corresponding paths of its resources), and a render directory that has no manifest (a broken render). A project with no render at all is not a failure: "
                                "the check prints a not applied line with the command that applies it and exits 0. The answer packs.none: true says the project uses no project packs; "
                                "the check then passes with no render, and fails if a pack is linked to a role of the project. It also reports a rendered file that differs from "
                                "the library copy (even when the manifest was edited with it), a changed file mode, a group- or world-writable "
                                "render, a malformed manifest, and a manifest that names another project or whose role scoping is not advisory.\n"
                                "It ends with a section, skills a session would load, that gives every skill a session opened in the checkout would load one state: "
                                "qargi (a library pack with approved content, or a skill shipped with qargi), accepted (skill accept), drifted (accepted, "
                                "but its content changed: this exits 1), excluded (switched off in the provider's settings; qargi only reads them) or unmanaged "
                                "(everything else, shown with what to do about it; this does not change the exit status). When the checkout's skills directory "
                                "is not linked to the render it adds a note naming packs link.")),
            "link": verb("Make the project's checkout load its packs by itself", [("PROJECT", "project")], [LOCAL_TARGET, PLAN, APPROVED],
                         desc=("--target selects an eligible local runtime by session.render_target; omitted uses the project's member runtime. A secondary target links only skills, "
                               "with link.project dir-symlink. It does not link agents or memory; project link/unlink retain their default behavior and syntax. "
                               "Distinct runtime paths can be linked side by side; a shared destination already owned by another runtime refuses. "
                               "The provider's project skills directory in the repository (for Claude Code .claude/skills) becomes a symbolic link to the render "
                               "made by packs apply --target. Without --approved it prints the plan, the skills a session would load, and a plan token; apply with "
                               "--plan TOKEN --approved. If the directory is absent it creates the link; if it is already that link it says so and exits 0. It refuses "
                               "a link to anywhere else, a symlinked parent, a checkout that is not the top of a git work tree, a missing render, and a path "
                               "the repository tracks (checkout-tracked-conflict). If it is a real directory the plan lists each skill in it as same, differs or new against the library and "
                               "offers skill import and skill link for the new ones; apply then moves the directory to the backup name (skills.qargi-backup "
                               "beside it) and links, so skills not imported stop loading until they are. Nothing is deleted. The plan shows the exclude lines for "
                               "the managed paths (the link, and the backup when there is one); apply edits the repository's local exclude file "
                               "(.git/info/exclude; the repository's own for a linked worktree) to add them before it links. With core.ignoreCase true "
                               "it refuses while another case variant of a path exists. A provider that has no such directory is "
                               "refused (exit 3). Every verb that takes --target (packs apply, packs check), packs link and unlink, skill accept and marshal handoff "
                               "exit 2 when the project has no provider (qargi project set P models.provider NAME). A local member's guard refuses it.")),
            "unlink": verb("Undo packs link", [("PROJECT", "project")], [LOCAL_TARGET, PLAN, APPROVED],
                           desc=("Use the same --target as link for a secondary runtime. Removes only the symbolic link that points to this project's selected runtime render and, if the backup exists, moves it back to the skills "
                                 "directory. Refuses a link to anywhere else, a real directory in its place, a backup with no link of ours, and a path the repository "
                                 "tracks (checkout-tracked-conflict). Takes the exclude lines of the link and the backup out of the repository's local exclude file "
                                 "once they are gone, except a line another worktree's link still needs. Same plan token "
                                 "and approval as link; nothing else is deleted. Owned unlink and backup recovery remain available after composition drift or render manifest corruption. "
                                 "They also survive lost skills support or verification, including a harmless library-provider reseal, when sealed runtime identity and a safe skills path and link mode remain available. "
                                 "Cleanup preserves sealed extension composition and skips current pack reviews and capability-verification prerequisites. Missing, ambiguous, unsealed or drifted identity and unsafe layouts refuse. "
                                 "Default cleanup retains optional target and link-mode compatibility. Explicit targets retain their identity and mode checks. Combined project unlink follows the same rule. Fresh apply, check and link retain their loading eligibility and render validation checks.")),
        },
    },
    "start": {
        "summary": "Start a standby cloud session for an instance",
        "desc": "Cloud only, and only when your request names it. The session's spend ceiling comes from the deployment.",
        "scripts": ["session.sh"],
        "usage": [("NAME", "instance:cloud")],
        "opts": [opt("--label", "a task slug for the session title", "SLUG"),
                 opt("--role", "the role a base session runs (required for <project>-worker and <project>-reviewer)", "ROLE"),
                 opt("--profile", "the profile of the role (default: the role's own)", "PROFILE"),
                 opt("--opt-in", "confirm an opt-in profile such as researcher"), ASKED],
    },
    "send": {
        "summary": "Send a task to an idle cloud session",
        "desc": ("The text is the whole brief: TASK, DONE (a command whose exit status decides it), BASE, SCOPE and so on. The session "
                 "is titled <instance>-<label>; use the same slug for the agent/<slug> branch."),
        "scripts": ["session.sh"],
        "usage": [("NAME", "instance:cloud"), ("TASK", "none")],
        "opts": [opt("--label", "the task slug (required)", "SLUG"), opt("--session", "send to this session", "SID", "session:idle"),
                 opt("--new", "start a new session first"),
                 opt("--role", "the role a base session runs (required for <project>-worker and <project>-reviewer)", "ROLE"),
                 opt("--profile", "the profile of the role (default: the role's own)", "PROFILE"),
                 opt("--opt-in", "confirm an opt-in profile such as researcher"), ASKED],
        "examples": ['qargi send acme-build "$BRIEF" --label rename-verb --asked "use the cloud builder for this"'],
    },
    "status": {
        "summary": "Show tracked cloud sessions, or one session",
        "scripts": ["session.sh"],
        "usage": [("SID|NAME", "target", True)],
    },
    "report": {
        "summary": "Cost per applied change, what waits for review, what looks stuck",
        "desc": ("Read-only. From the session tracker: per instance and in total, the sessions by review state and status, the spend "
                 "(list_cost, in the units of the budget flags: cents, per the docs) and the spend per applied session, how long each "
                 "session pending review has waited (oldest first), the sessions that look stale (running, or idle and pending review, "
                 "with no refresh for --stale-after), the idle sessions split by why they stopped when that is recorded, and the time "
                 "from creation to close. A second section lists local runs from the run directories qargi local prepare made: finished "
                 "(manifest DONE or BLOCKED), no manifest and still changing, or no manifest and quiet for --local-stale-after "
                 "(possibly stalled). The output says what it cannot tell you; it never prints a session's note or request. "
                 "approvals reads the audit log instead and counts, for each verb and project, the lines with the owner's words, how many of those repeat words used before (a count: no word is printed, nor a "
                 "hash of one) and the lines without words. For feature finish it gives the finishes without and with words, those begun and not completed, and the time from the passing suite run to the "
                 "finish, called at most this long waiting, since the reviews are in it. A verb whose words mostly repeat is named as a candidate for a change of class (qargi help approvals); nothing is "
                 "changed. A line that cannot be read is counted and named by its number, a rotated log beside the file is named and not read, and the output says what is not measured. It exits 1 when the "
                 "log cannot be read. docs/flow/owner-rules.md says what each count means."),
        "scripts": ["report.py", "approvals_report.py"],
        "usage": [("WHAT", ("approvals",), True)],
        "opts": [opt("--since", "only sessions and runs started on or after this date (2026-10-01)", "DATE"),
                 opt("--instance", "only this instance's sessions (leaves the local runs out)", "NAME", "instance"),
                 opt("--stale-after", "a running or idle-pending cloud session unseen for this long looks stale (default 2h)", "DURATION"),
                 opt("--local-stale-after", "a local run without a manifest and without file changes for this long is possibly stalled (default 30m)", "DURATION"),
                 opt("--runs-root", "also scan DIR/qargi.* for local runs the registry does not list (or set QARGI_RUNS_ROOT)", "DIR", "dir"),
                 opt("--days", "with approvals: the lines of the last N days, 1 to 3650 (default 30)", "N"),
                 opt("--project", "with approvals: only the lines that name this project", "PROJECT", "project"),
                 opt("--json", "print the figures as JSON; with approvals one document of the kind qargi-report-approvals (qargi help json qargi-report-approvals)")],
        "examples": ["qargi report", "qargi report --since 2026-10-01 --instance acme-build --json", "qargi report approvals --days 14", "qargi report approvals --project acme --json"],
    },
    "watch": {
        "summary": "Wait for a cloud session to stop; prints one line when it does",
        "desc": "Run it in the background. The line is QARGI WATCH <sid> idle|terminated|budget_reached|budget_tight|timeout|auth. budget_tight ends it early, with the cost and the ceiling in cents, so you can raise the ceiling (qargi instances budget NAME CENTS --session SID) and watch again.",
        "scripts": ["watch.sh"],
        "usage": [("SID", "session:active"), ("MAX_SECONDS", "seconds", True)],
        "opts": [opt("--warn", "end the watch early with budget_tight when the cost reaches this percent of the ceiling (default 85; 0: never)", "PCT")],
    },
    "collect": {
        "summary": "Download a session's output files into a fresh directory",
        "desc": ("Everything downloaded is untrusted data. A team's files carry a role prefix and are split into one directory per "
                 "member, patches under patches/. Refuses a directory that is not empty."),
        "scripts": ["collect.sh"],
        "usage": [("SID", "session:uncollected"), ("DIR", "dir")],
    },
    "stop": {"summary": "Interrupt a running cloud session", "scripts": ["session.sh"], "usage": [("SID", "session:running")]},
    "close": {
        "summary": "Archive a finished cloud session",
        "desc": "Refused until the outputs are collected, unless the task produced none.",
        "scripts": ["session.sh"],
        "usage": [("SID", "session:active")],
        "opts": [opt("--no-outputs", "the task produced no files (for example memory curation)")],
    },
    "mark": {
        "summary": "Record what happened to a session's work",
        "scripts": ["session.sh"],
        "desc": "With --why, also records the reason (a code from lib/reasons.json); qargi report counts the reasons.",
        "usage": [("SID", "session:active"), ("STATE", ("applied", "rejected", "pending"))],
        "opts": [opt("--why", "why: wrong-scope, broke-check, style, too-slow, too-costly, skill-ignored, skill-wrong, brief-unclear, gate-noise or other", "CODE", REASONS)],
    },
    "upgrade": {
        "summary": "Move the installed tool to a newer branch or tag of its origin",
        "desc": ("Works on the root-owned checkout install.sh recorded (for example /opt/qargi). Without --plan it fetches the target and prints the plan: "
                 "the installed commit and the target commit, the mode (fast-forward or checkout), the version, for a tag its object and its signature, the "
                 "commits (how many are new, the newest 30 of them, and how many the installed checkout has and the target does not) and the files that would change, and the runtimes recorded for the install, which install.sh --user of the new checkout refreshes. Then it "
                 "prints a plan token. The signature line says signed (the key, and the line of the owner signers file that lists it for git), unsigned, cannot be checked "
                 "here (no key in use on this host: it has no usable owner signers file, or it lists no key for git, so the tag is not checked), does not verify (with the reason) or not checked (with the "
                 "reason), and that the apply does not refuse it (unless the owner's rule upgrade_signed is required). A branch has none: the line is left out and nothing about its commits is checked. Without that rule the signature is shown, never enforced: an unsigned tag can be applied. "
                 "Local edits of tracked files in the installed checkout are neither covered nor removed: a note: line counts them. "
                 "Lines that start with note: are reminders and are not under the token. The token covers what every other line is made from (qargi plan show TOKEN lists it); of the signature "
                 "it covers the answer with its code, and for a signed tag the key and the content of the owner signers file. An apply whose plan differs is refused (plan-stale) and names "
                 "what moved. With --plan TOKEN alone the upgrade goes without the owner's words when all of these hold, and is refused otherwise (upgrade-needs-words, exit 1, with each condition that fails and nothing changed): "
                 "tool (the installed qargi runs it, not another checkout), data (QARGI_STATE and QARGI_CONF are not set or name the places of the installed tool, and QARGI_HOME or HOME does not lead away from the home of the account, when that has the same tool installed), forward (the target contains the installed commit), followed (it is the tip of the branch the install follows, which is the branch checked out there when it tracks the branch of its name on origin, or a release tag: a tag named as the version of its commit, which origin has not replaced since it was fetched), "
                 "suite (no whole-suite run holds or waits for the slot of this machine), member (no member runs here, of any project: a live runner or member, or an attempt that has started and has no end; a run that is only prepared, or has ended, does not count, "
                 "and a member inside the lead's own session is not seen), table (the class table and the built-in rules of the target, read as data, ask no less than the installed ones: qargi help approvals; its code is not compared) and rule (the owner's rules let it: upgrade is auto and the person's autonomy is act; the autonomy of a project does not count: qargi help prefs). "
                 "The plan says in note: lines what holds now, and the apply reads them again right before it changes anything. The audit line then names the old and the new commit, that there were no words, and the command that goes back. "
                 "With --approved \"...\" too, the owner's words, the conditions do not count. "
                 "With the owner's rule upgrade_signed set to required, a target other than a tag signed with a key in use on this host is refused, with words too (upgrade-unsigned, exit 1; upgrade-rules-unread when the rule reads so because the rules file holds something that is not understood: the refusal names it and its repair). "
                 "An apply takes a lock (a second apply waits for the first, then reads everything anew), checks that the installed checkout has not moved and "
                 "moves it to exactly the commit the plan named: a branch on the current branch goes forward only (fast-forward), another branch is checked out at that commit, a tag is "
                 "checked out detached. If the checkout is then not exactly there, it stops, says where it is and runs nothing of it. install.sh --user then runs as you; an apply with neither a runtime nor the command recorded for the install is refused before anything is fetched (a command installed without skills is relinked and gets none). "
                 "When the installed tool is already at the target, the line that says so names the command that finishes an install that was cut short. "
                 "The git commands that write into the checkout run through sudo (QARGI_SUDO names another command). So does the compile of its lib/ to bytecode. install.sh --user also adds missing baseline packs to your library, unlinked; a constant line of the plan says what approving runs. Then the version now installed checks every stored project (qargi doctor --stored, offline, for at most 5 minutes) and prints its rows, "
                 "each warning with the command that clears it; when that check cannot run, a note says so and the upgrade has still succeeded. It is not part of the plan or its token. Last come, one line each, "
                 "the skills of your library that qargi ships and whose copy differs from the shipped one, with the command that takes the shipped text (it only reports; "
                 "see qargi help skill check). A member or agent cannot use it (member-lead-verb, exit 2)."),
        "scripts": ["upgrade.sh"],
        "opts": [opt("--branch", "the branch to move to (default: the installed checkout's current branch)", "BRANCH"),
                 opt("--tag", "a tag to check out instead", "TAG"), PLAN, APPROVED],
        "examples": ["qargi upgrade --branch develop", "qargi upgrade --branch develop --plan 1a2b3c4d5e6f", "qargi upgrade --branch develop --plan 1a2b3c4d5e6f --approved \"upgrade to develop\"", "qargi upgrade --tag v0.2.0"],
    },
    "methodology": {
        "summary": "List and inspect the development and release methodologies",
        "desc": ("A methodology is the way a project is developed and released, as data: its branches, versioning and changelog, test tiers, "
                 "CI, release steps and deployment options, and the generic files a new project starts with. Two ship with qargi: gitflow, and plain for a project whose output is documents (one long-lived branch, main, and no feature, release or hotfix branches, no tag and no version); "
                 "add your own under ~/.qargi/config/methodologies/NAME/ (methodology.json and a scaffold/ directory). Today a methodology sets "
                 "the files and parameters a project starts with and a few patterns; the feature, release and branch verbs name develop and master themselves. "
                 "A methodology whose flow is plain (the key flow in methodology.json: gitflow by default) has exactly one long-lived branch and none of the release patterns; qargi feature, release (hotfixes included), branch prune, upstream and changelog renumber refuse such a project with the refusal methodology-no-flow (exit 2, nothing changed), while qargi local prepare, run, verify, close and clean, qargi review check, save and apply, and qargi backlog work with --base set to its branch. A methodology whose flow is not a valid value (or whose methodology.json cannot be read) is refused by those verbs as a plain one is, never run as gitflow; one that is not found is not refused. "
                 "These verbs only read; qargi project new and adopt write, and only after a plan."),
        "scripts": ["methodology.py"],
        "verbs": {
            "list": verb("List the methodologies and where they live"),
            "show": verb("Print a methodology: flow, branches, tests, CI, release steps (or the work steps of a plain one), parameters, scaffold, deployment options", [("NAME", "methodology")]),
            "check": verb("Validate one methodology, or all of them", [("[NAME]", "methodology")], desc="Names each problem. A methodology with the flow plain must have exactly one long-lived branch and a task pattern, and none of branches.feature, release, hotfix and tag, after_release, release and versioning. The optional work is a list of steps, each a non-empty line of text."),
            "files": verb("Print the scaffold rendered with the parameters, writing nothing", [("NAME", "methodology")],
                          [opt("--param", "a parameter as name=value (repeat)", "NAME=VALUE")],
                          examples=["qargi methodology files gitflow --param project=acme --param test_command='make test'"]),
            "deployment": verb("List the deployment options, or print one option's instructions", [("NAME", "methodology"), ("[ID]", "none")]),
        },
    },
    "cloud": {
        "summary": "Which ant profile and workspace each project uses",
        "desc": ("A project can be bound to an ant profile and the workspace that profile must reach (the project's optional cloud answer). "
                 "Every qargi command about that project then runs ant under that profile, and a cloud call is refused if the profile no "
                 "longer reaches the workspace, so work never lands in another project's workspace. A project without a binding uses ant's "
                 "active profile. qargi stores and checks the binding; it never reads or writes a token. login runs ant auth login on your "
                 "terminal; a member or a script cannot."),
        "scripts": ["cloud.py"],
        "verbs": {
            "list": verb("Print every project's binding"),
            "show": verb("Print one project's binding", [("PROJECT", "project", True)]),
            "set": verb("Bind a project to an ant profile and a workspace", [("PROJECT", "project")],
                        [opt("--profile", "the ant profile name", "NAME"), opt("--workspace-id", "the workspace the profile must reach (wrkspc_...)", "ID")]),
            "unset": verb("Remove a project's binding", [("PROJECT", "project")]),
            "check": verb("Check that the profile exists and reaches the workspace (reads the ant profile only)", [("PROJECT", "project", True)]),
            "login": verb("Log the project's profile in, bound to its workspace (your terminal only)", [("PROJECT", "project")]),
        },
        "examples": ["qargi cloud set qargi --profile qargi --workspace-id wrkspc_01AbC...", "qargi cloud login qargi", "qargi cloud check"],
    },
    "provider": {
        "summary": "List and check the model providers: tiers, models and what each can do",
        "desc": ("A provider is a descriptor, lib/providers/NAME.json, with one schema for every provider: the model each tier "
                 "(fast, balanced, deep, frontier) maps to, with the date and source it was verified, the effort levels it understands, "
                 "the one surface it serves (local or cloud) and a capability matrix for it: model and effort overrides at dispatch, a fixed tool "
                 "list per agent, a read-only barrier, a session budget ceiling, memory stores, skills and MCP. A capability that is not "
                 "verified counts as not supported. Optional dispatch.home.skills_dir is a validated private-home destination for opt-in command member snapshots; this structural declaration does not qualify actual loading or change capability dates. A provider with no read-only barrier on its surface cannot serve the review role there "
                 "unless you accept that with qargi provider accept. The project's models.provider chooses the provider; there is no default, and a verb that needs one refuses a project with none (exit 2). "
                 "A family name (what several runtimes of one vendor share) stands for the runtime of a surface only in a project's models.provider and in provider of; "
                 "every verb that takes a NAME (show, check, model, addenda, adapter-run, effective, require-barrier, layout, launch, require-skills) takes a runtime name, and a family name is refused as an unknown provider."),
        "scripts": ["provider.py", "provider.sh", "conformance/library.py"],
        "verbs": {
            "list": verb("List the providers with the surface each serves and whether the descriptor is clean"),
            "show": verb("Print one provider: tiers and models, effort levels and its capability matrix", [("NAME", "none")],
                         [opt("--json", "machine-readable"), opt("--project", "show it as this project sees it, with its verified extensions composed in", "PROJECT", "project")],
                         desc="For a shipped runtime whose definition declares dispatch.version_argv and the pin dispatch.qualify.client_version, the text output asks the program local run would start for its version (with --project, the program that project's runs start: the owner's pin models.runtime_exec.local.NAME when there is one) and prints a warn line for client-version when VERSION, the second word of the line NAME VERSION, is not the pin; the line names the program, the line and the pin. It is shown only and leaves the exit status unchanged; a library runtime is never asked. With --json the client is never queried."),
            "accept": verb("Record the owner's acceptance of a missing read-only barrier, read exposure or local write runs without a member sandbox, or pin a runtime's program", [("NAME", "none")],
                           [opt("--surface", "the surface the acceptance covers", "SURFACE", ("local", "cloud")),
                            opt("--no-barrier", "accept running the review role without a read-only barrier on that surface"),
                            opt("--no-sandbox", "accept local members without the member sandbox for the write class only"),
                            opt("--reads", "acknowledge that reads are not confined for members on that command runtime (local surface only), once for the project and runtime"),
                            opt("--executable", "pin the native program members of the runtime are started with (local surface only): an absolute path that is its own real path", "PATH", "file"),
                            opt("--script", "with --executable: the script the program runs, pinned too", "PATH", "file"),
                            opt("--flag", "with --script: an option of the program put before the script, a dash and one letter; at most four, repeat it for each", "FLAG"),
                            opt("--clear", "remove the program pinned for the runtime"),
                            opt("--project", "the project whose answers record it (default: the project of the current directory)", "PROJECT", "project"),
                            opt("--asked", "your words asking for it", "WORDS"), opt("--approved", "your words approving the plan", "WORDS"),
                            opt("--plan", "the plan token printed without it", "TOKEN")],
                           desc="Choose one of --no-barrier, --no-sandbox, --reads, --executable and --clear. Without --plan and --approved the command prints what it would record and a plan token. "
                                "With --executable PATH (--surface local; NAME is the project's own runtime or an enabled extra runtime) it pins the program a member of NAME is started with: "
                                "models.runtime_exec.local.NAME = {program, sha256, script?: {path, sha256, flags?}, by, at}. PATH must be absolute and normal, its own real path, a regular executable file "
                                "and a native program of the platform (its first bytes are the magic of lib/member-sandbox.json native, ELF on Linux when the file names none): a script or a launcher is refused as the program; "
                                "pin its interpreter with --executable and the script with --script PATH (absolute, normal, its own real path, a regular file), with up to four --flag words like -E put before it. "
                                "The plan shows the path, sha256, owner uid and mode of each file and the record; the token is made of those lines, so a file that changes before the apply makes it stale (plan-stale). "
                                "Applied with --plan TOKEN --approved WORDS it stores the record and one audit line (provider:accept-exec). While the record is there a member of NAME is started with exactly that program "
                                "and never one found on PATH: a file that no longer matches its sha256 is refused when a run starts. --clear removes the record, with its own plan and token, and the audit line provider:accept-exec-clear. "
                                "--asked is optional with --executable and --clear (it goes into the audit line). qargi project set, unset and init refuse models.runtime_exec, and an answers file that drops it is refused too. A member run refuses the verb. "
                                "With --no-sandbox, use --surface local and name the project's own runtime or an enabled extra runtime. This exception covers the write class only. Read-only members still require the sandbox. "
                                "Without the member sandbox a member's own program runs as your user and can write the approved copies, the registry and the records of the runs in qargi's state, so local verify and local clean then rest on its good behaviour. "
                                "Apply with --plan TOKEN --approved WORDS. The owner's words must contain members are not sandboxed as whole words, ignoring case and runs of whitespace. "
                                "The command records models.accept_no_sandbox.local.NAME as {by, at, reason} with the --asked words as the reason and writes an audit entry. "
                                "With --no-barrier the command writes models.accept_no_barrier.SURFACE "
                                "(who, when, why) to the project's answers and the audit log. It is the only way a provider surface whose read-only barrier "
                                "is not supported can serve the review role. "
                                "With --reads (the local surface; NAME is the project's own runtime or one of its extra runtimes) it records the owner's acknowledgement of read exposure: "
                                "a command runtime with dispatch.reads.confined false or no dispatch.reads can expose files the account can read. "
                                "The strong member sandbox masks host homes and protected paths. Visible data can still reach the model service and transcript. "
                                "The plan prints the statement the extra-runtime plan prints (the line of reads-warning), what would be recorded and a token; applied with --plan TOKEN --approved WORDS, the words must contain reads are not confined "
                                "(letter case and runs of blanks ignored, matched as words), else the refusal runtime-reads-unacknowledged and the token stays good. It writes models.reads_ack.local.NAME ({by, at}) and one audit line (provider:accept-reads). A member run refuses it (the acknowledgement is the owner's: nothing stores models.reads_ack in a member run). "
                                "The acknowledgement covers one project and runtime. Enabling an extra runtime with unconfined reads stores it too. Without acknowledgement on a weak run, qargi local prepare prints READS=not acknowledged for NAME and continues. "
                                "The signin_paths of the run evidence and the secret scan only detect an exposure. Neither stops a member from reading. A runtime that confines reads, or works in the session, has nothing to acknowledge."),
            "check": verb("Validate a definition (a library name or a directory) and say what degrades", [("NAME|DIR", "none")],
                          [opt("--project", "check it as this project composes it with its enabled extensions", "PROJECT", "project")],
                          desc="Fails on a definition that breaks the schema, a name that differs from its file, a missing tier or an unknown capability. "
                               "Warns on a verified date that is missing and says which capabilities count as not supported because of it, and which roles "
                               "therefore cannot be served (for example review where the read-only barrier is not supported)."),
            "new": verb("Scaffold a provider, catalog or extension pack in the library", [("NAME", "none")],
                        [opt("--kind", "provider, catalog or extension", "KIND", ("provider", "catalog", "extension")), opt("--from", "start from this provider's definition", "NAME"), PLAN, APPROVED],
                        desc="Plan, token, approval, as for a skill. The pack is stored unsealed and counts for nothing until sealed."),
            "import": verb("Import a provider pack from a directory, a JSON file or an https git URL, after a review", [("SOURCE", "file")],
                           [opt("--name", "store it under this name", "NAME"), opt("--ref", "the git ref to pin", "REF"), opt("--path", "a subdirectory of the source", "SUB"), PLAN, APPROVED, EXEC],
                           desc=("The review lists files, executables (with hash and interpreter), URLs, network commands and secret findings. Binaries, archives, symlinks and secrets are refused; "
                                 "opaque blobs are flagged. A pack with executables also needs --approve-exec naming each. Stored sealed, never enabled; a shipped or existing name is refused.")),
            "seal": verb("Record the current content of a library provider pack as approved", [("NAME", "none")], [PLAN, APPROVED, EXEC]),
            "remove": verb("Remove a library provider pack", [("NAME", "none")], [PLAN, APPROVED]),
            "enable": verb("Let a project use a library extension pack, or start members on one more local runtime (--runtime)", [("PROJECT", "project"), ("EXTENSION", "none", True)], [RUNTIME_GATE, OPTION_GATE, ASKED_WORDS, PLAN, APPROVED, EXEC],
                           desc=("An extension adds resources or capabilities to a runtime for one project. It counts only once it is sealed and verified. "
                                 "With --runtime NAME (and no extension) it allows an extra runtime: the project may then start members on NAME beside its own local runtime (models.extra_runtimes.local), "
                                 "chosen by a profile (profiles.NAME.runtime) or by one task (qargi local prepare --runtime NAME). NAME is a command runtime of the local surface (a shipped one, or a library pack that is sealed and unchanged) that is not the project's own; "
                                 "else the refusal runtime-unusable names which of the three fails. Without --plan and --approved it prints the plan and a token and changes nothing: the runtime, its origin and the executable it would resolve; "
                                 "each link source of its home as FROM -> TO with the real path, present or missing, and that it is not inside ~/.codex (a source that would be refused refuses the plan too, with no token); that runs sharing a plain link's source run one at a time and that a private copy (COPY in place of LINK) lets its runs overlap; "
                                 "the whole barrier note; that a read-only role runs on it under the partial barrier (no provider accept is asked and none counts), and that a read-only member reads and reports and runs nothing that writes; "
                                 "that its model and effort are requested, not confirmed while the override claims are unverified; the reads warning when the runtime does not confine reads (dispatch.reads), with the words the approval must carry; "
                                 "the tool packs each role would get on it and that their MCP servers run outside the sandbox; the hidden paths and what the runtime lacks (a guard hook, managed member skills, pack renders). "
                                 "Applied with --plan TOKEN --approved WORDS it writes models.extra_runtimes.local and one audit line (provider:enable). For a runtime that does not confine reads the owner's words must contain reads are not confined "
                                 "(letter case and runs of blanks ignored, matched as words), else the refusal runtime-reads-unacknowledged and the token stays good: the lead passes the owner's words on and never writes the phrase itself. Those words are the owner's acknowledgement of the exposure, and the apply stores it too (models.reads_ack.local.NAME = {by, at}; the audit line says reads-acknowledged). In a member run nothing stores models.reads_ack (it is refused there, whatever the verb). "
                                 "With --runtime NAME --option OPT, NAME being a runtime the project has enabled (its own or an extra one: else runtime-not-enabled), it enables a run option the definition of NAME declares (dispatch.run_config.options; an option that is not declared does not exist), "
                                 "for the profiles of the project that select it (profiles.NAME.options): a run of such a profile gets the run's configuration file with the option's settings over the baseline, and nothing else changed; every other run gets the baseline alone. "
                                 "The plan prints the settings the option adds to the run's file, in that file's format; that the tool it opens runs outside the sandbox, may spend, and that qargi does not measure that; where it may write; the reads warning of the runtime; "
                                 "whether the option is verified (verified_on of the definition: null is not yet); the profiles that could select it; and the phrase of the option, which the owner's approval words must contain (as words, letter case and runs of blanks ignored), "
                                 "else the refusal runtime-option-unacknowledged and the token stays good. It is for the run classes its declaration names, which the plan prints (classes: write always, read-only only when named): a read-only run whose profile selects an option for write runs only is refused at prepare (runtime-option-class), and a read-only run that gets one whose tool runs outside the sandbox leaves an audit line (local:read-only-option). Applied it writes models.run_options.local.NAME, the digest of the option's declaration as the plan showed it (models.run_options.declared.NAME.OPT: a run of a profile that selects the option is refused at prepare when the definition has changed it since, until the owner disables and enables it again) and one audit line (provider:enable-option). "
                                 "A lead's verb: the guard refuses it to a member. The project's own runtime, one already enabled and a name that is not a runtime are refused; nothing is changed.")),
            "disable": verb("Stop a project using a library extension pack, one extra local runtime (--runtime), or one run option of a runtime (--runtime --option)", [("PROJECT", "project"), ("EXTENSION", "none", True)], [RUNTIME_GATE, OPTION_GATE, ASKED_WORDS, PLAN, APPROVED],
                            desc=("With --runtime NAME it takes NAME out of models.extra_runtimes.local, with a plan and a token as for enable and no phrase to say. It is refused, with no token, while a profile names the runtime "
                                  "(unset profiles.NAME.runtime first: qargi project unset PROJECT profiles.NAME.runtime). Runs prepared for it are refused when they start (runtime-drift: prepare again); "
                                  "finished runs are verified, reviewed, applied, closed and cleaned as before, because those verbs ask for no runtime. "
                                  "With --runtime NAME --option OPT it takes OPT out of models.run_options.local.NAME, with its own plan and token and no phrase to say; it is refused, with no token, while a profile selects the option "
                                  "(take it out of profiles.NAME.options first). Runs prepared with it are refused when they start (prepare again). Disabling the runtime itself is refused, with no token, while an option of it is enabled: disable the options first.")),
            "runtimes": verb("Print the runtimes the project's local surface runs members on", [("PROJECT", "project")],
                             desc=("The line primary NAME (the project's own local runtime, models.provider.local), then a line extra NAME for each runtime of models.extra_runtimes.local, each once. "
                                   "Read-only and open to a member. Exit 2 for a project with no local runtime or no such project.")),
            "reads-warning": verb("Print the line that says what a member on a local runtime can read, when its sandbox does not confine reads", [("NAME", "none")],
                                  desc=("The line the plans of provider enable --runtime, project new, project attach and project set models.provider.local print: members on NAME can read the real ~/.codex (the paths the definition names under dispatch.reads.exposes, "
                                        "and what they hold) and whatever else this account can read: reads are not confined. A definition with no dispatch.reads counts as not confining reads, with no path named. "
                                        "Nothing is printed for a runtime that confines reads or works in the session. Read-only and open to a member.")),
            "reads-ack": verb("Print whether the owner has acknowledged what a member on a local runtime can read, for one project and runtime", [("PROJECT", "project"), ("RUNTIME", "none")],
                              desc=("Prints one word: not-needed (the runtime confines reads or works in the session), acknowledged (models.reads_ack.local.RUNTIME holds the owner's record {by, at}), "
                                    "missing (reads are not confined and the project has no record: qargi provider accept RUNTIME --surface local --reads, or qargi provider enable PROJECT --runtime RUNTIME for an extra runtime) "
                                    "or unknown (the runtime cannot be resolved; nothing is assumed in its favour). Exit 0 for not-needed and acknowledged, 1 for missing and unknown. "
                                    "The one question qargi local prepare, the delivery of member skills and the review checks ask. Read-only and open to a member, which may never write the acknowledgement.")),
            "adapter-run": verb("Run one verb of a runtime's adapter (a library pack's adapter runs only as a sealed private copy, removed afterwards)", [("NAME", "none"), ("SURFACE", "none"), ("VERB", "none")],
                                [opt("--check", "check that the adapter and the verb exist and print nothing else")],
                                desc="NAME is a runtime name, not a family name. A verb the definition does not list exits 3."),
            "addenda": verb("Print the texts a runtime's definition adds to the member contract (a cloud agent's prompt, or the run's contract directory on the local surface)", [("NAME", "none"), ("SURFACE", "none")],
                            desc="NAME is a runtime name, not a family name. resources.contract_addenda of the definition: plain text files in its own directory, printed in the order it lists them; nothing when it lists none. "
                                 "A file that is missing, is not text or leaves the directory is refused."),
            "notes": verb("Print a note of the project's runtime (local unless --surface cloud), or list the topics it has", [("TOPIC", "none", True)],
                          [opt("--project", "the project whose runtime is asked (default: the one in effect)", "PROJECT", "project"),
                           opt("--surface", "the surface whose runtime is asked (default local); the cloud runtime's notes say where a hosted session keeps its outputs and clones (output-dir, clone-dir)", "SURFACE", ("local", "cloud")),
                           opt("--lead-runtime", "the runtime of the lead's own session, when it is not the project's: the notes about the lead's session are read from it "
                                                 "(default: QARGI_LEAD_RUNTIME when it is set and not empty; with neither, every note is the project's runtime's, as before)", "NAME"),
                           opt("--runtime", "answer the notes about the members from this runtime of the project (its own, or one of models.extra_runtimes.local) in place of the project's own; local surface only, and not with --run", "NAME"),
                           opt("--run", "answer them from the runtime the lead's registry records for this run directory (the project's own for a run whose line names none; nothing is read from the directory); local surface only, and not with --runtime", "RUN", "dir")],
                          desc="The notes of a runtime's definition say how it does what a skill asks of it (how a lead starts a member, where it keeps its skills). "
                               "With a TOPIC the text is printed; without, the names of the topics, one per line. The definition is the runtime's composed with the project's "
                               "enabled extensions. A topic the runtime does not have, or a runtime with no notes, is exit 1, naming both and listing the topics there are; a project with no runtime on the surface, or a runtime that cannot be used as it stands (a library pack not sealed or changed since it was sealed, an unreadable definition), is exit 2 (a refusal; there is no default). Read-only. "
                               "A lead whose session runs on another runtime than the project's members names its own with --lead-runtime NAME or QARGI_LEAD_RUNTIME (the option wins). "
                               "A definition lists the topics that are about the lead's own session (lead_notes: its identity, its own model, how it searches, where it loads its skills from); "
                               "those are then answered by the lead runtime, and every other topic (how a member is started, what a member returns) by the project's runtime as before. "
                               "The list of topics is both. A topic the lead runtime lists needs the project but not the project's runtime. "
                               "How a member is started and what it returns (spawn, member-out) are instructions for a lead on the project's runtime when that runtime starts a member inside the lead's own session (dispatch mode in-session): "
                               "for a lead on another runtime they are unsupported, exit 3, saying that the members of this project cannot be started from this lead, and the list of topics leaves the two out. "
                               "NAME is a runtime of the local surface that can be used as it stands, by its own name (not a family's), whatever --surface says; any other name is unsupported, exit 3, whatever is asked. "
                               "Both refusals say whether the option or the variable named the lead runtime. "
                               "A topic the project's runtime lists as about a lead's session and the lead runtime does not have is unsupported too, exit 3: it is never answered by the project's runtime. "
                               "The name selects which definition is read and nothing else: nothing is stored or changed, and no identity, approval or permission depends on it. "
                               "A project with extra runtimes starts members on more than one runtime, and the notes about members depend on the runtime a member runs on: --runtime NAME (one the project has enabled) or --run RUN (the runtime of that run) names it, "
                               "and spawn, member-out and message are then that runtime's (provider notes spawn --run RUN says qargi local run RUN for a run on a command runtime, and the session's tool for one on an in-session runtime); a runtime the project does not enable, "
                               "a run the registry does not name and a run of another project are refused, exit 2, naming the runtimes the project has. The topics about the lead's own session keep to the lead runtime. With neither option the notes are the project's own runtime's, as before, "
                               "and a project without extra runtimes gets the same text for every topic."),
            "model": verb("Print the model a runtime maps a tier to on a surface", [("NAME", "none"), ("SURFACE", "none"), ("TIER", "none")],
                          desc="NAME is a runtime name, not a family name."),
            "attest": verb("Record a capability you verified by hand or by a paid run (never runs or spends anything itself)", [("NAME", "none"), ("CAPABILITY", "none")],
                           [opt("--asked", "your words asking for this spend check", "WORDS"), opt("--did", "what was run, in your words", "TEXT"),
                            opt("--result", "the outcome", "RESULT", ("pass", "fail")), opt("--cost-cents", "what it cost, in cents", "N"),
                            opt("--cleanup", "what was cleaned up afterwards", "TEXT"), opt("--note", "anything else worth keeping", "TEXT"), PLAN, APPROVED],
                           desc="Asked each time: without the facts it prints what it needs and why. A failed result removes the earlier record."),
        },
    },
    "prefs": {
        "summary": "The owner's lasting rules, read by every lead session at its start",
        "desc": ("A rule is stored once, for the person (every project) or for one project, and stays until it is changed. The project's value wins over the person's, the person's over the "
                 "built-in one; lists and notes add up. Where several stored projects hold the repository, a session reads the strictest value over all of them. The keys: " + "; ".join(
                     "%s (%s)" % (k, "%s; built in %s" % (" or ".join(s["values"]), s["default"]) if s["kind"] == "choice" else s["title"][0].lower() + s["title"][1:]) for k, s in _PREFERENCES.items()) + ". "
                 "Without the owner's words a feature finish goes only when its conditions hold: finish and autonomy do not ask and no path of ask_paths is changed (qargi help feature finish). "
                 "A verb that always_ask names, for the person or a project that the call names or that holds the current directory, is refused without the owner's words also where it needs none "
                 "(always-ask, exit 1): show the owner what it is to do, then the same call with --approved and their words, which the audit log keeps. "
                 "A lead stores a rule after the owner says it in the chat, when it makes qargi ask more or is about style. What makes qargi ask less is stored only after a yes at the owner's own terminal "
                 "(prefs-terminal, exit 2, with the command to run there): the strict value of a choice taken back, its loose value written down, a word taken off a list, every change of a note (it can say anything) and "
                 "every key this version does not know. For a project the change is judged on the project's own rules, so its loose value needs the terminal also where the person has none. "
                 "A value that is not known reads as the one that asks most, and a file that cannot be read makes every normal operation read as asked, and upgrade_signed as required. "
                 "prefs show says for each key whether a verb holds it or the session is only told it: autonomy is held for a finish and an upgrade alone. No rule passes a failed or missing check, none is an approval of an act, and none shortens what is asked each time (qargi help approvals). It does not prove who stored it: a lead runs as your user, so it "
                 "could write the file by hand or start a process that looks like your terminal; a change made here has a line in the audit log (the keys and which way they went, never the values). "
                 "A member's run is refused every one of these verbs (member-lead-verb, exit 2)."),
        "scripts": ["prefs.py"],
        "verbs": {
            "show": verb("Print the rules in effect, where each comes from, and what a rule does not prove", [], [RULES_OPT, PERSON_OPT],
                         desc="Without an option: the project in effect, else the person's rules."),
            "set": verb("Store values: KEY=VALUE for a choice, KEY+=WORD and KEY-=WORD for a list", [("KEY=VALUE", "none")], [PERSON_OPT, RULES_OPT],
                        desc="Takes one or more. All of a call is stored or none of it. always_ask takes the verbs qargi help approvals names, ask_paths takes path patterns without blanks (* any text, ? one character, [ab] one of those, and a path as it is written).",
                        examples=["qargi prefs set --person autonomy=ask", "qargi prefs set --project notes finish=ask 'ask_paths+=deploy/*'", "qargi prefs set --person 'always_ask+=branch prune'"]),
            "unset": verb("Take a key back to not set", [("KEY", "none")], [PERSON_OPT, RULES_OPT],
                          desc="Takes one or more keys. It also takes away a key this version does not know (at the terminal), and works for the rules a removed project left."),
            "note": verb("Keep up to two lines of your own that every session reads (at your terminal)", [],
                         [PERSON_OPT, RULES_OPT, opt("--add", "add a line of at most 100 characters", "LINE"), opt("--remove", "take away note number N", "N"), opt("--clear", "take away every note")],
                         desc="A note adds to the rules and never takes a question away; sessions are told so. It is kept at the terminal only, because qargi cannot tell what a sentence permits."),
            "setup": verb("Go through the choices one by one (at your terminal)", [], [PERSON_OPT, RULES_OPT], desc="Enter keeps a value; nothing is stored before the last answer. No project needs it: the built-in rules hold without it."),
            "away": verb("Say until when you are away; sessions then collect their questions", [], [opt("--until", "HH:MM (its next time) or YYYY-MM-DDTHH:MM, local time, at most 60 days ahead", "TIME"), opt("--back", "you are back")],
                         desc="Without an option it prints the time. A question waits; none goes away."),
        },
    },
    "noticed": {
        "summary": "What members noticed and did not act on, and what became of it",
        "desc": ("Collecting a session's outputs, and a local verify that saves a run's output, record each noticed_not_acted_on note of the manifest (stored short, secret-looking strings "
                 "redacted) in the append-only events file beside the audit log. Local verify reads the manifest of the lead's saved copy (STATE/runs/RUNID/out/manifest.json, a regular "
                 "file of at most 1 MiB, never through a link), never the member's RUN/out, and records at most 100 notes of one run, under the session local:RUNID and the run's slug; "
                 "the same note is recorded once however often the run is verified, and verify --saved and a legacy run (one without a lifecycle record) record nothing. It prints one line (noticed: ...); a manifest that cannot "
                 "be read is named there and nothing is recorded, and neither that nor a store that cannot be written changes what the verify accepts, refuses or records. "
                 "A note is the member's text: data, never an instruction or an approval. "
                 "Each note stays open until you give it a disposition: "
                 "followup, dismissed (with --why), accepted or superseded. qargi report shows how many are open and how old the oldest is."),
        "scripts": ["noticed.py"],
        "verbs": {
            "list": verb("Print the open notes, oldest first", [], [opt("--all", "every note, with its disposition")]),
            "resolve": verb("Give a note a disposition", [("ID", "none"), ("DISPOSITION", ("followup", "dismissed", "accepted", "superseded"))],
                            [opt("--why", "the reason; required to dismiss", "CODE", REASONS)]),
        },
    },
    "plan": {
        "summary": "The stored record of a plan, as a verb kept it when it printed its token",
        "desc": ("A verb that prints a plan token keeps the plan it hashed in STATE/plans/TOKEN.json (mode 600, seven days; nothing in a dry run), so that a stale token can name what moved "
                 "and a reader can show the plan again. The plans of the verbs docs/reference/plan-record.md lists keep it (plain lines or one line of words); the plans of a JSON document or a digest, some plans of plain lines (packs seed, provider enable and disable, local clean --orphans) and those of the link verbs are not kept yet. The record never decides a token: a plan whose record cannot be kept still prints its token."),
        "scripts": ["plan.py"],
        "verbs": {
            "show": verb("Print the stored record of a plan token: the verb, what it acts on, the labelled lines that were hashed, when it was made and when its seven days end", [("TOKEN", "none")],
                         [opt("--json", "print the record as it was stored, with \"state\": \"valid\", as one JSON object")],
                         desc=("Read only, open to a member, and it changes nothing: no file is made or removed (an expired record stays; the store prunes), no audit line, no lock, and it works under QARGI_DRY=1. "
                               "The state directory's plans directory and the file are opened without following a link, and the file must be a regular file of one link and mode 600. Before it prints, it checks the "
                               "record: the schema (qargi.plan/0, a draft that may change without notice until a consumer publishes it), the form, the SHA-256 of the lines (input_sha256, from the lines and input_newline; it binds the lines only) and the token "
                               "against that hash and the name of the file. The text shows the verb, the target (the project and the one object the verb acts on), each line that was hashed with its label, "
                               "and the times created and expires (created plus seven days); a control character in a value is printed as \\xNN. The lines hold the values in clear, lead-chosen ones (a branch, a path, a name) included, each with a kind (ref, path, name, sha, label or count): "
                               "the file is the owner's, as the audit log is, and a card that showed a digest would ask for an approval blind. --json prints the record as stored (schema, verb, context, target, lines, "
                               "input_sha256, input_newline, token, created, expires and the basis qargi plan-stale reads) and adds \"state\": \"valid\". "
                               "Exit status: 0; 1 for a refusal: plan-unknown (the token is not 12 hex digits, no such file, or a file of before the schema), plan-expired (expires is past; QARGI_PLAN_NOW stands for the clock in tests) "
                               "or plan-record-invalid (a link, a file of the wrong kind or mode, one that cannot be read, bad JSON, an unknown schema, a record that is malformed or whose lines do not hash to the token); 2 for a usage error. "
                               "The token is the first 12 hex digits of input_sha256: a card is bound to input_sha256, not to the token. Expiry is not checked when a plan is applied."),
                         examples=["qargi plan show 1a2b3c4d5e6f", "qargi plan show 1a2b3c4d5e6f --json"]),
        },
    },
    "track": {
        "summary": "Track a session that was started elsewhere (for example in the console)",
        "scripts": ["session.sh"],
        "usage": [("NAME", "instance:cloud"), ("SID", "none")],
        "opts": [ASKED],
    },
    "local": {
        "summary": "Prepare, verify, close, list and clean a local run, its git without credentials",
        "desc": ("The agent works in a clone whose origin points to a bare copy. The bare copy has no remote, and the clone's origin push URL is disabled. "
                 "The agent runs git through a credential-less wrapper, and "
                 "verify compares snapshots of the real repository's local refs and origin's heads and tags, excluding refs/qargi/ and refs/check-record/. "
                 "Filesystem and network protections depend on the selected runtime. "
                 "See docs/development/architecture.md for accepted differences and runtime protection boundaries."),
        "scripts": ["local.sh"],
        "verbs": {
            "run": verb("Run a task through a command runtime (a vendor CLI) in a prepared run; --dry-run prints what would run", [("RUN", "dir")],
                        [opt("--task", "the file with the task block (default RUN/task.md)", "FILE", "file"), opt("--model", "override the prepared model with a tier, catalog alias/id or pattern-matching id; a different model needs supported per_dispatch_model_override", "MODEL"),
                         opt("--effort", "override the prepared effort level; a changed native control needs supported per_dispatch_effort_override; a null control is omitted with a note", "LEVEL"), opt("--timeout", "seconds before the process group is killed (default from the definition; ASCII digits, at most nine)", "S"),
                         opt("--wait", "seconds to wait for the lane of a plain sign-in link held by another run, and for the lock a refresh of a private sign-in takes, then refuse with lane-busy (nothing recorded, no --again needed); 0 does not wait at all; without it the wait has no bound; ASCII digits, at most nine; a refresh that is needed only after the run is recorded waits for its lock without a bound", "SECONDS"),
                         opt("--again", "open a fresh strict attempt in the same prepared run; invalidate current verification before output changes"), opt("--dry-run", "print the argv, the working directory and the prompt, and run nothing")],
                        desc=("Command runs prepared now use the lead's private request when --model or --effort is omitted, independently for each option. The resolved profile, logical base, requested model/id and effort, role, class and runtime are private authority; RUN/request.json, RUN/profile, RUN/ability and RUN/class are mirrors. Changes to the runtime, dispatch mode, catalog, selected profile inputs, composition or effective capability/barrier policy refuse before launch with re-prepare guidance, even with explicit overrides. "
                              "Explicit model overrides follow the current catalog's id/alias policy; a pattern-matching id is accepted as syntax, without claiming vendor access. Changing the model or a non-null native effort control needs its capability verified yes or partial (unverified counts as unsupported). Repeating the prepared value needs no override capability; null effort controls are omitted with a note. Empty explicit model/effort values refuse. These are requests, never observed identity claims. "
                              "Existing lifecycle records without a prepared request retain their former balanced-model/no-effort defaults and override validation; no request is inferred or backfilled from RUN or saved files. Genuinely unmarked legacy runs still require re-prepare for runtime dispatch. "
                              "New prepared runs use private attempt authority. Dispatch, verify, apply, close and clean share one lifecycle lock and refuse active or unknown members, including discard. Applied, closed or cleaned runs cannot be retried. Dry-run and preflight refusal preserve previous output; setup or spawn failure after the attempt commit leaves it unverified and retains earlier saved evidence. Opted-in member snapshots validate content and selection drift read-only, print MEMBER_SKILLS_DIR and names/approval hashes on dry-run, and publish private staged bytes after lifecycle begin into dispatch.home.skills_dir. Foreign/replaced destinations or missing ownership refuse; cleanup requires recorded group quiescence and validates staged identity before deletion. Interrupted cleanup resumes through native --again; dry-run only inspects. Save/verify prove frozen evidence independently of current configuration/review. "
                              "Retry epochs precede ref collection. Lead-written report manifests use the private prepared base commit. TERM, HUP and INT before begin leave a not-started attempt; uncatchable death without a recorded child remains unknown and refuses recovery. Only a kernel report that the recorded process group is absent proves it gone. An addressable group with no live member in a process listing, including unreaped zombies, remains busy or unknown; inaccessible evidence remains unknown. "
                              "Only for a runtime whose dispatch mode is command; a runtime that works inside the session (dispatch mode in-session) is refused: dispatch it as its notes say (qargi provider notes spawn). "
                              "A project answer models.instruction_budget.RUNTIME adds the instruction-file budget to the run's configuration file at the key the definition names (--dry-run prints RUN_CONFIG_INSTRUCTION_BUDGET=KEY=BYTES, RUN/dispatch.json records run_config.instruction_budget), and binds the prepared request when set, so changing it after prepare is refused with re-prepare guidance; a project with none gets the file it always had. A run whose profile selects options gets the run's configuration file with their settings over the baseline (--dry-run prints RUN_CONFIG_OPTIONS=, the settings each applies; RUN_CONFIG_BASELINE= stays the definition's baseline), RUN/dispatch.json records run_config.options (names only) and the run prints RUN_OPTIONS=; the options bind the prepared request, so one enabled, selected or edited after prepare is refused with re-prepare guidance. "
                              "The command is built from the definition without a shell. It gets a scrubbed environment with run defaults and allowed variables. Output goes to OUT/transcript. When a whole-suite run holds the host as the run starts (qargi suite status), one note on standard error says until about when; the run neither waits for it nor is refused. "
                              "For a command name, --dry-run prints COMMAND= with the native program and ARGV= with the expanded definition. Replace ARGV[0] with COMMAND. "
                              "An owner pin (models.runtime_exec.local.NAME) wins over PATH. If a pinned file changes, the run stops without fallback. For a pinned script, --dry-run also prints "
                              "COMMAND_PREFIX= as a JSON array of interpreter flags followed by the script path. Insert these after COMMAND, before ARGV[1:]. "
                              "Without a pin, qargi searches PATH for a native program, following up to two plain launchers without executing them. Both dry and actual runs print "
                              "LAUNCHER=PATH arguments not carried: COUNT for each followed launcher with extra arguments. qargi counts these arguments without printing, recording or passing their values. "
                              "RUN/dispatch.json records the program in command, the prefix in client.prefix and each launcher's path, whole-file sha256 and discarded_arg_count in client.chain. "
                              "RUN/dispatch.json says what the run was given and binds what it returned: skills (only when managed member skills were delivered: the destination directory, each skill's name and approval hash, and the sha256 of the delivered snapshot manifest; a run with no delivery has no skills key), "
                              "checkout_skills (only when the clone commits skills under .agents/skills at the base: their names, as prepare printed them in CHECKOUT_SKILLS=, with the entry '.agents/skills: not all listed (REASON)' when the list is not complete), "
                              "client (for a resolved command name or a runtime with dispatch.version_argv, the executable and its sha256. With dispatch.version_argv it also records the version line from one request or version null with the reason if unavailable. A failed version request alone does not fail the run), "
                              "catalog_settings (an object with omit_skill_descriptions and compress_skill_paths, the two client features that change what the skills catalog shows: each is unset, as qargi sets neither, or the value the run set, read from the run's configuration file and from the configuration overrides of its argv (-c, --config, --enable, --disable; the last one wins, and a -c features table is read too), never asked of the client; unparsed when a file or an override does not parse, when a -c features table leaves out a feature set before it, or when a profile may set the feature), and, once the run has ended, transcript_sha256 and report_sha256: transcript_sha256 is the sha256 of the member's output as the runner copied it into OUT/transcript while the member ran (the member writes into a pipe, never into the file, so a transcript rewritten afterwards is told from the stream), report_sha256 that of OUT/report.md when it is there; local verify recomputes both from the files and compares them. "
                              "For a runtime with dispatch.version_argv and the pin dispatch.qualify.client_version, --dry-run prints CLIENT_QUALIFIED=PIN (nothing is run for it: the version is read when the run starts, where the member starts: in its sandbox when it has one), "
                              "and the run compares VERSION, the second word of the line NAME VERSION, exactly with the pin: when it is another version a note on standard error says so before the member starts, and the run goes on; "
                              "after TRANSCRIPT= it prints CLIENT=LINE (qualified PIN), with ': differs' or ': the line is not NAME VERSION' after the pin, or CLIENT=unknown (REASON; qualified PIN). "
                              "The version line (as qargi keeps text from a member's stream: printable ASCII, 1 to 80 characters) and the pin are kept in the launch fact of the attempt (launched.client of the private lifecycle record); RUN/dispatch.json is removed by qargi local clean, and the outcome receipt keeps that fact (attempts[].launched.client). "
                              "Every run then prints MODEL_REPORTED=NAME (the transcript names it; requested MODEL): NAME is the last text at the model pointer of the runtime's usage rule (dispatch.output.usage.model), kept only when it is printable ASCII of 1 to 80 characters; else MODEL_REPORTED=none (REASON; requested MODEL), for example when the rule names no model pointer or no usage line names a model. It is shown only, nothing is judged from it, and an alias asked for is not called a difference from the id the transcript names. "
                              "Before an actual launch qargi probes the runtime's dispatch.sandbox again. SANDBOX=strong means the process sandbox passed its probe. "
                              "A missing or unavailable sandbox stops the run (member-sandbox-off) unless the owner accepted --no-sandbox for this project's write runs on this runtime (SANDBOX=weak). "
                              "Read-only runs always require the sandbox as well as the runtime barrier or its separate acceptance. See docs/members-and-providers/member-sandbox.md. A library pack's executable runs only from its sealed copy. "
                              "For a read-only member whose final message is the report and who cannot write, local run scans BASE_SHA..HEAD in the clone before launch. If the scan fails or cannot run, it prints the verdict and exits 1 without recording an attempt. On a pass it prints SECRET_SCAN= with the verdict, adds that line to the prompt, records secret_scan in RUN/dispatch.json and includes the secret-scan gate in the report manifest. The member quotes the line once under # Checked. "
                              "The runtime may refuse a run whose paths its sandbox hides from the member (dispatch.hidden_paths, /dev for codex): a clone, contract, git wrapper, OUT or TMP there that the run's class does not show refuses it before it starts (exit 2), naming the path and the fix. "
                              "When the member can write the clone's .git (the argv grants it, or the class has no sandbox arguments), a change to what git there would run (.git/config, hooks/, info/) is named in a GITDIR=changed: line and git_dir of RUN/dispatch.json; never run git in that clone. "
                              "A runtime that refreshes the sign-in it is given in place declares its link private (dispatch.home.link[].private): the member gets a copy of its own in the run home (a regular file, mode 600, made exclusively and removed when the run ends) with a placeholder in place of the refresh token, so it cannot refresh and cannot race; the runs that share such a source take no lock and overlap (a plain link keeps its lock, one run at a time). A run whose bound (timeout_s, or --timeout) plus the margin (900 s unless the definition says) would outlive the access token in the copy is refused before anything is made or recorded (exit 1, runtime-signin-expiring: the seconds left, the bound, the margin and the login that makes a new sign-in), and again once the locks are held; a source that is not a JSON object or has no token with an expiry is refused (exit 2). Nothing is written to the source, and what the runtime writes to the copy goes with it (a note says it changed). The member still gets a live access token in its own home, as the link gave it: the read barrier is unchanged, but the refresh token no longer reaches the member. The real sign-in is refreshed by the run itself when the definition declares private.refresh (below), else by the lead with the runtime's own login. --dry-run prints HOME_COPIES=NAME<-PATH, and RUN/dispatch.json records home.private (the name, the paths set and the seconds left at the start, never a value). "
                              "A run that finds the lane of its plain sign-in link held says so on standard error, names the holder from the lane record beside the lock (lead, run and how long it has held it) and, when several runs wait, its place among them (the order they start in: only the first waiter polls the lock, and a run that finds others waiting queues behind them); the lock is held by the member too, so a runner killed with SIGKILL leaves the lane held until the member's process group ends, and a lock file that was removed or replaced while the run waited is noticed (the run takes the file that is there); a lock file replaced while a run holds it does not free the lane: a run whose flock succeeds on the new file lets it go again and waits (or is refused as lane-busy) while the lane record beside it names another holder that is alive. --wait SECONDS bounds the wait for that lane, and for the lock a refresh of a private sign-in takes (below), as long as the run is not recorded (counted once from the start of the wait, not again when a lock file is replaced meanwhile): at the bound the run is refused as lane-busy (exit 1) before its attempt is recorded and before anything is made, so a plain run of it starts once the lane is free; --wait 0 does not wait in line; whatever the bound, the lock is tried again three times, 20 milliseconds apart, before the run is refused (a probe of qargi local list --lanes may hold the lock at that very moment, and the refusal is then not its). Without --wait the wait has no bound, as it always had. qargi local list --lanes shows who holds each lane and who waits. "
                              "A private link that declares a refresh (dispatch.home.link[].private.refresh; codex does) has its real sign-in refreshed by the run when the token would not last the run's bound and margin: the runner takes the lock beside the source (--wait bounds that wait too, until the run is recorded; a refresh that is needed only after that waits without a bound), reads the source again (another run may have refreshed it), and otherwise runs the declared command once (read-only, in a scratch directory, the home variable naming the source's directory, its output discarded and never printed), prints qargi: refreshing the sign-in of RUNTIME (expires in N s) and reads the source again; a refreshed token counts when it lasts at least the larger of the run's need (bound plus margin) and the definition's min_remaining_seconds (not their sum); a command that fails, times out, leaves a process that cannot be stopped (its result is then not read, and the lane stays held while that process lives) or leaves a token that does not last refuses the run (runtime-signin-expiring, cause refresh-failed), with no second try. Not verified against the real runtime: no probe has seen codex exec refresh an expiring token, and a refresh that does not extend the token fails closed as refresh-failed. dispatch.json records home.private[].refreshed (true or false); --dry-run prints HOME_REFRESH= and refreshes nothing, and local prepare never does. The command holds the lock too (it is given the descriptor, as a member is), so a runner killed with SIGKILL leaves the lane held until the command ends, and the lane record names it as the member. "
                              "The run starts on the runtime it was prepared for (the runtime of its registry line; for a run whose project had no extra runtimes at prepare, the project's own): it is refused with runtime-drift, nothing started, when that runtime is no longer enabled for the project, no longer sealed, local and started by a command, or when its definition, catalog, composition, profile or policy changed since prepare; prepare the run again. --runtime is not an option here. "
                              "Exit status: 0 the command succeeded, 1 it failed (or a usage error, such as no task block, or a private sign-in that ends inside the run's bound: runtime-signin-expiring), 2 refused (a barrier the run cannot have, a refused definition), 3 the runtime cannot be run this way (not a command runtime, its command is not on PATH), 4 transport (the definition maps the command's exit to it).")),
            "prepare": verb("Make the clone and the wrapper for a local agent", [],
                            [opt("--repo", "the local repository", "DIR", "dir"), opt("--repo-url", "clone a private repository from this https URL (no user name, password, query or # in it: a token goes in --credential-file)", "URL"),
                             opt("--credential-file", "token file for --repo-url", "FILE", "file"), opt("--base", "the base branch", "BRANCH", "branch"),
                             opt("--slug", "the task slug (branch agent/<slug>)", "SLUG"), opt("--scratch", "where to put the run", "DIR", "dir"),
                             opt("--role", "the task's role, written to RUN/ability, with its class in RUN/class and in your registry (the registry's decides); a read-only role keeps the clone unchanged (default build)", "ROLE", "workrole"),
                             opt("--profile", "the profile to dispatch under (for example advisor or auditor for review); command runtimes also resolve omitted profiles by role, then class fallback, before making run artifacts; the class must fit the role", "NAME"),
                             opt("--runtime", "the local runtime this run is prepared for: the project's own or one it enabled (provider enable --runtime); default the runtime the profile names (profiles.NAME.runtime), else the project's own. A runtime not enabled is refused (runtime-not-enabled)", "NAME"),
                             opt("--task-file", "the file with the task: prepare then writes the whole task block to RUN/task.md for every runtime (refused when the file is empty, not a regular file, a link, over 1 MiB, or has a line that starts SCOPE:); needs --done", "FILE", "file"),
                             opt("--done", "the check that says the task is done, as one command line. A role that writes must have one, with or without --task-file (prepare-no-done); the run's registry line keeps it, with the paths of --scope. A read-only role gives it with --task-file. Refused when it is empty, has several lines or bash -n cannot parse it, and when the word that starts any of its simple commands (at the start of the line and after ; & && || | ( or $(, past NAME=value words and redirections) is not an executable on PATH, a shell builtin or keyword, or a script, so prose that only contains an operator (coverage > 80%) is refused (a first word with a slash is a file of BASE, a file under a --scope path that the task may create, or an absolute one; with --repo-url a relative path is taken as given; a later word with a slash is not looked up, since a cd may precede it). Only command words are checked, never the arguments", "COMMAND"),
                             opt("--scope", "a path the task may change, relative, with no space, comma or .. in it (repeat for several; a directory, a file or a glob); written as the SCOPE: line, which qargi review check applies as the limit. Without it the line says none (with --task-file)", "PATH"),
                             opt("--medium", "the medium of the task (qargi medium list): the task block gets a MEDIUM section, and verify checks the spec the member returns; needs --task-file. Refused when the medium is unknown, unapproved or drifted, the role is not one it names, or its mode is render", "NAME")],
                            desc=("The run is prepared for one runtime: --runtime, else the runtime the profile names, else the project's own, and that runtime is used where the project's own was: the contract addenda, the mode, the prepared request, the read-only barrier (the barrier of an extra runtime is its own: runtime-barrier-missing for one that has none, whatever the project accepted for its own runtime) and the hidden-paths check. "
                                  "A project with extra runtimes (models.extra_runtimes.local not empty) sees more: RUNTIME=NAME for every run, the project's own too; RUNTIME_OVERRIDE=profile P names R, resolved in NAME: MODEL EFFORT when --runtime differs from the runtime the profile names (also profile P names no runtime (OWN) when it names none and --runtime picks an extra one; nothing when --runtime equals the profile's runtime, or is the project's own for a profile that names none); "
                                  "and MEMBER_SKILLS=none (not delivered to an extra runtime) for a run on an extra runtime, which freezes no managed member skills. Its registry line carries model_confirmed (display only: whether the runtime's model override is verified); a project without extra runtimes sees no such word or key. The registry line of every run names its profile, its runtime and the model asked for, when there is one, for the review history (qargi history). "
                                  "Under a coordinator label (QARGI_ACTOR, qargi help coordinator) the base must be feature/ followed by the label's feature, and the run's registry line records the label (actor) and the feature (feature); a run prepared without a label has neither field. "
                                  "Command runtimes resolve the role's explicit or implicit profile before RUN, TMP or the clone is made, without member registration. The logical worker/reviewer base, requested model and effort, class and runtime are retained in lead-owned private lifecycle authority, bound to runtime/mode/catalog/profile/policy inputs. RUN/request.json and RUN/profile mirror that request for inspection; they cannot authorize selection or accept drift. MEMBER names the logical base, MODEL the requested id or alias, and EFFORT the requested level, including when the runtime has no native effort control. "
                                  "A run whose profile selects an option the project enabled for the runtime (profiles.NAME.options, qargi provider enable --runtime NAME --option OPT) prints RUN_OPTIONS=NAME (what it opens: hosted, outside the sandbox, may spend) and RUN_OPTIONS_PHRASE=NAME: PHRASE (the phrase the owner approved it with); a project and a profile with none print nothing new and bind nothing new. A read-only run whose profile selects an option for write runs only (its declaration's classes do not name read-only) is refused (runtime-option-class) before anything is made, and a read-only run that gets an option whose tool runs outside the sandbox leaves one audit line (local:read-only-option); a selection the project did not enable, or the definition does not declare, is refused (exit 2). "
                                  "Managed member snapshots default off. With packs member-skills enabled, the project's own runtime needs a verified yes or partial skills claim to freeze a role-specific snapshot, even an empty one. Otherwise prepare and run print MEMBER_SKILLS=none (R: skills claim unverified) and dispatch.json records the value as member_skills. "
                                  "The SKILLS: line lists selected names only. Prepare passes a digest of the names and approval hashes to the lifecycle. If the selection changes before the snapshot is frozen (a link, exclusion, compatibility or approval changes), prepare is undone and nothing is registered. "
                                  "A clone that commits skills under .agents/skills at the base prints CHECKOUT_SKILLS=NAME,... (read from the whole tree of the base commit: each SKILL.md at any depth gives the name in its front matter, and one below the top level also the name of its directory; a quoted key, a byte-order mark and a flow or block value are read as a YAML reader takes them), which the run's dispatch.json repeats; a client such as codex loads them on its own, so one with the name of a selected managed skill (compared in one case and Unicode form) refuses the run (member-skills-name-collision) before it is registered, since which of the two the model followed could not be told. "
                                  "A symbolic link or a submodule anywhere under .agents/skills (or as .agents or .agents/skills), a SKILL.md or a set of them too large to read, a tree past the entry bound, or a SKILL.md whose front matter is outside the plain subset the reader reads whole (an escape, an anchor, an alias, a tag, a name over several lines, a line break of YAML 1.1: the reason is 'has front matter outside the plain subset', naming the path) make the list incomplete: the list then carries the entry '.agents/skills: not all listed (REASON)', and prepare refuses a run that selects managed skills beside it, naming the path; without a selection nothing is refused and the entry only records that the list is not complete. "
                                  "Exact prepared-request hashes stay unchanged, so a changed shipped home declaration requires re-prepare. With --task-file, prepare writes RUN/task.md, the task block, for every runtime, and prints TASK_FILE=RUN/task.md; the lead hands the member that path unchanged. Its sections, in this order, the text that is the same for every run of the role first and holding no path of the run, so that a runtime can cache it: "
                                  "the member contract (its core, the part of the run's class and the runtime's contract addenda, the texts the run's contract directory holds), ROLE (with the class), ABILITY (the role's text), PROFILE (the text of the repository's profile, ~/.qargi/config/profiles/<repository>.md, when there is one: <repository> is the name of the project's repo.path directory, else the last part of its repo.url, else the project's name, for a run in a stored project, and the name of the --repo directory or the last part of --repo-url for a repository in no project, a worktree at another path included; a link, a file that is not regular or is empty, and one with a line that starts SCOPE: are left out); "
                                  "then the part of the run: CARD, BASE, BASE_SHA, SCOPE (one line, the paths comma separated, or none), RUN_DIR, CLONE, OUT, TMP, GIT, CONTRACT, SUBMODULES, RUN_OPTIONS (each run option with its phrase), SKILLS (the names of the managed member skills selected for the run, comma separated, or none for an empty selection; a run given none, with the opt-in off, on an extra runtime or in-session, has no SKILLS line), MEDIUM (a --medium run's section), NOTES and MEMORY (the tiers that exist) when there are any, TASK (the file), and DONE as the last line. "
                                  "When the clone's instruction file (dispatch.instruction_budget.files of the run's runtime: AGENTS.override.md or AGENTS.md for codex) is longer than the bytes the runtime reads, prepare prints one qargi: warning line on standard error naming the file, its size and the budget, "
                                  "and the NOTES section of the task block carries the same line, so the lead and the member know its tail is never read; prepare never raises the budget (models.instruction_budget.RUNTIME, set by the project, does, and a run then writes it into the runtime's configuration file). "
                                  "When an in-session profile that prepare resolves (--profile, or the role's own under --runtime) pins a model ID that has no alias in the runtime and no tier, the member's own definition runs and the ID is not used: "
                                  "prepare prints one qargi: warning line on standard error naming the ID, the profile and the member, and MODEL stays -; a tier, a command runtime and a profile with no model print none. "
                                  "Every input is checked before anything is made, and a refusal makes no run. Without the flag no task.md is written, and the member is given no profile. "
                                  "After the blank line prepare prints REPO_PROFILE=PATH (sha256 FIRST-12-DIGITS), in the task block, or REPO_PROFILE=none: REASON (no such file, and what it is named after; a link; not a regular file; not readable; empty; a SCOPE: line; no task block). The registry line of the run keeps it as repo_profile ({file, sha256}, or {file: null, why: REASON-WORD}; file is null too for a name that is not of the form [A-Za-z0-9][A-Za-z0-9._-]{0,63}.md) and the effort asked for as effort, and the outcome receipt of qargi local clean copies both (repo_profile, asked_effort).\n"
                                  "For a selected local runtime the sandbox probe reports SANDBOX=strong, SANDBOX=unknown (REASON) or SANDBOX=weak (accepted by WHO at WHEN). Only a write role can use a sandbox exception. "
                                  "With one, an in-session write run is weak even when the probe passes. A command runtime is weak only when its process sandbox is missing or fails its probe. "
                                  "An in-session task card supplies a BOX envelope for each shell call. A command runtime uses a process sandbox and gets no envelope. "
                                  "Prints KEY=value lines: RUN, ROLE, CLASS, PROFILE (the resolved command profile; in-session, the role's own unless --profile), MEMBER, MODEL and EFFORT (for a command request or explicit --profile), CLONE, OUT, TMP, GIT, "
                                  "BASE_SHA, CONTRACT (the run's own copy of the member contract: core.md, the part of the run's class, write.md or read-only.md, manifest.example.json and the contract addenda of the run's local runtime as runtime-addenda.md) and, when the role declares "
                                  "submodules (roles.ROLE.tools, kind submodule) and the clone got them, SUBMODULES=path,...; CHECKOUT_SKILLS=NAME,... when the clone commits skills under .agents/skills at the base (nested skills included; the entry .agents/skills: not all listed (REASON) when a link, a submodule or a size bound leaves the list incomplete). Each declared submodule is checked out in the clone from the lead's copy of its objects "
                                  "(the checkout at REPO/PATH, else the modules directory), offline: a mirror with no remote under RUN/sub and git submodule update from it, push URL disabled. A commit "
                                  "the lead's copy lacks, a submodule not initialised there, or a run made with --repo-url, is a note on stderr; nothing is fetched. "
                                  "Then a blank line and a TASK-BLOCK PATHS block (RUN_DIR, CLONE, OUT, TMP, GIT, BASE_SHA, CONTRACT) to copy into the task, and in a stored project a TASK-BLOCK MEMORY block. "
                                  "A caller that evals the output must stop at the blank line.\n"
                                  "When the project (found by matching the repository against the stored answers) has a render for its local runtime "
                                  "(packs apply --target RUNTIME) that has drifted, prepare also prints a WARNING block to stderr with the "
                                  "findings and the fix, packs apply --target RUNTIME PROJECT. The run goes on, and stdout and the "
                                  "TASK-BLOCK PATHS block are unchanged.\n"
                                  "A --scratch on a tmpfs (/dev/shm, often /tmp) is warned about on stderr: a reboot empties it and loses the run (its clone, commits "
                                  "and output); prefer a directory on disk, such as ~/.cache/qargi-runs.\n"
                                  "The runtime may refuse a run whose paths its sandbox hides from the member (dispatch.hidden_paths, /dev for codex): prepare refuses it "
                                  "before it makes anything (exit 2), naming the path and the fix (--scratch on another filesystem). "
                                  "The place the run's TMP would be made in (/dev/shm, or QARGI_RUN_TMP) is not refused for it: when the runtime's sandbox hides that place from the member, whatever the class, "
                                  "TMP is made on disk instead, as RUN/tmp (mode 700, removed by clean with the run), and one `qargi: note: TMP is ...` line on standard error says so; "
                                  "a runtime that does not hide the place keeps TMP there. "
                                  "The temporary parent is resolved once before directory creation: QARGI_RUN_TMP accepts aliases, relative paths and ..; TMP in the display, task, registry and private ownership record is the canonical path. Cleanup uses that recorded path even if an alias is later repointed. "
                                  "TMP's identity (its device and inode and those of its parent) is read, and its generation token written, in the step that makes it, before the repository is cloned; "
                                  "when the directory at TMP is another one by the time the run is recorded, prepare refuses it [prepare-tmp-replaced] (exit 1): nothing is registered, "
                                  "the run directory is removed (but for a replaced RUN/tmp) and the directory at TMP is left as it is.\n"
                                  "--medium NAME (with --task-file) makes the task one of a medium pack, an added attribute: the code path of the run is the same. Before anything is made the medium is read from the lead's library, "
                                  "bound to its approval: an unknown medium is refused (medium-unknown), one that is not approved or whose content moved from its approval (medium-unapproved), a role that is not among the medium's produce.roles "
                                  "(medium-role), and a medium of mode render (medium-mode, not built yet: only mode patch is). The task block then holds a MEDIUM section before the CARD: the name, version and content hash, the spec path "
                                  "(the member writes the spec as text in its clone at that path and reports it), the place of a copy of spec.schema.json in the run (RUN/medium/spec.schema.json), the mechanical checks that will run and which "
                                  "gate, the egress rule, the words of the states (checked, judged, accepted: the word a code check earns is not used) and the skills the medium requires, with a warning for one the role is not linked to "
                                  "(the delivery of skills is not changed). prepare prints MEDIUM=NAME VERSION CONTENT_HASH, and the registry line records the name and the content hash (medium, medium_content). "
                                  "Without --medium nothing of this is written.")),
            "verify": verb("Compare observed repository refs with the run's current authoritative snapshot", [("RUN_DIR", "dir", True)],
                           [opt("--saved", "verify the lead's saved copy of a passed run whose directory is gone (ID: the name of the run directory, qargi.XXXXXX)", "ID"),
                            opt("--mine", "a coordinator's own runs: verify every open run whose recorded label is this session's QARGI_ACTOR, each as local verify RUN would; one line per run, the worst exit status; takes no RUN"),
                            opt("--timings", "print one timings: line when it ends with the seconds of each phase (checks, registry, snapshot, compare, save); with --mine, one line with the phases of all the runs added up and runs=N")],
                           desc=("--mine (the coordinator label, qargi help coordinator): the open runs are those the registry records under exactly QARGI_ACTOR and that are neither cleaned nor closed and whose directory exists; "
                                 "each is verified as qargi local verify RUN does, and one line says RUN, its slug, pass or fail with the exit status and, for a failure, the first line of what verify said. "
                                 "The exit status is the worst of them (3, then 2, then 1, then 0); with no open run it says so and exits 0. Without a valid QARGI_ACTOR it is a usage error (exit 2): the lead lists runs with local list and verifies one with local verify RUN. "
                                 "--mine takes no RUN and no --saved, and asks the repository and its origin for their refs once for all its runs (the first run that needs them asks; the answer is kept for this call only and never for another). "
                                 "Every verify records the seconds of each phase in the run's line of the registry (verify_timings: checks, registry, snapshot, compare, save), which outlives the run directory; --timings prints them. "
                                 "A verify that saves a copy of a run's output records the noticed_not_acted_on notes of the saved manifest (qargi help noticed) and prints one noticed: line; "
                                 "what it says, and a failure to record (one line on standard error), never changes what the verify accepts, refuses or records, nor its exit status.\n"
                                 "OUT without a report, for an uncollected run or a read-only run, is said with its likely cause: a runtime can refuse the member's write tool for a report file, so the file never reached OUT; "
                                 "the member is told to collect again or return its report as the final message. Saving a read-only run requires one nonempty report. If a dispatch required a scan and published no bound report, prepare a new run. "
                                 "Fails first, with exit 1 and \"OUT is empty: the member did not collect\", when the clone holds commits past BASE_SHA and RUN/out holds neither patches nor a report: "
                                 "the refs are compared all the same and their verdict is printed next to that message (exit 2 when the ref comparison fails), but nothing is recorded: the run is not verified, and the member must collect (its DONE needs ls OUT/patches to list the patches) before apply or close. "
                                 "Exits 2 when the ref comparison fails, 3 when the lead's registry does not vouch for the run: it is not in it, names no repository for it, or RUN/repo.path, repo.url or cred.path differ "
                                 "from it (the repository and the credential come from the registry; a member can write the run directory). "
                                 "It accepts the lead's own moves and names each one (\"develop moved by qargi feature finish\"): what the lead's ref journal records (the branches and tags "
                                 "that qargi's flow verbs move, push to origin or delete: feature finish and park, release and hotfix finish and push, branch prune, review apply, "
                                 "the parking branch following develop, a rewrite recorded with qargi ref record --rewrite, and the commits you made with git on a branch that "
                                 "release finish, hotfix finish, feature finish or branch prune then deleted, named as that verb's deletion; the commits you made with git on a release or hotfix branch "
                                 "and journaled with qargi release fix VERSION --record; a branch you deleted with git and recorded with qargi ref record --deleted, named as qargi ref deleted; "
                                 "a branch that still exists, or that you deleted or rewrote by hand and did not record, is not covered), a remote-tracking ref of origin that says what origin has "
                                 "(a fetch), the parking branch (repo.parking_branch, default scratch) fast-forwarded to develop's tip, by hand too, and the branches and branches of origin you noted "
                                 "(qargi ref note: a ref that did not exist when the run was prepared; one the run's agent could have made or moved and you did not note still fails). "
                                 "It also leaves out the harness's own bridge branches: a branch worktree-bridge-NAME while the locked worktree bridge-NAME of the harness (in its worktrees directory under the main checkout) holds it and its moves are fast-forwards (or once the worktree and the branch are gone). "
                                 "The refs a runtime or harness creates in the repository can be declared in the project answer runs.owned_refs, a list of glob patterns for full ref names "
                                 "(qargi project set PROJECT runs.owned_refs '[\"refs/heads/foo-*\"]'; only the lead sets it, and project validate checks it): a local ref that matches one is accepted in either phase and "
                                 "named (\"foo-x created; accepted: refs/heads/foo-* (owned by the runtime, per runs.owned_refs)\"). A pattern needs a literal prefix of at least 3 characters after refs/NAMESPACE/, "
                                 "may not match develop, master, a repo.long_lived branch, or be able to match anything inside the git-flow branches (agent/, feature/, release/, hotfix/) or the tags (rel*/0* is refused as release/ is), "
                                 "and a ref is never taken as owned when it is the base of a run that is not cleaned or closed, a worktree-bridge-* branch, a git-flow branch or a tag; a ref that matches no valid pattern is checked as before, in the strict phase too. "
                                 "The answers verify and clean read (runs.owned_refs, repo.long_lived, repo.parking_branch) are the copy prepare took into your registry, "
                                 "not the stored file of the day: a change of them takes effect on the runs prepared after it (one exception, for a plain local clean only: see local clean). "
                                 "New runs compare against private prepared and attempt snapshots, epoch and phase; RUN/verified, refs.before, started and dispatch.json are diagnostic mirrors. After a passing verify, later verify and clean also accept "
                                 "your fast-forwards of develop and master and of agent|feature|release|hotfix/* branches, and new branches there. Other observed, non-exempt ref differences fail. "
                                 "For --repo runs, snapshots cover local refs and available origin heads/tags, excluding refs/qargi/ and refs/check-record/. --repo-url observes only the URL's heads/tags. When the remote is unavailable at both observations, verification may pass while remote refs remain unobserved. A change in availability fails the comparison. Transient activity and other destinations require separate evidence. "
                                 "Run it on every run before merging any of them. "
                                 "It also recomputes the sha256 of OUT/transcript and OUT/report.md and compares them with what RUN/dispatch.json recorded when the run ended (transcript_sha256, the hash of the stream the member wrote, which the runner took itself; report_sha256), and fails with exit 1, naming the file, when one no longer matches (it was changed, or removed, after the run, or the transcript is not what the member wrote); nothing is recorded then. "
                                 "A run made before those hashes were recorded is not failed for that alone: verify says on one line that its transcript and report are not checked. "
                                 "A passing verify saves OUT in <state>/runs/<run id>/ bound to the prepared identity, attempt and generation. Repeated live or --saved verification reuses that copy and advances the private ref snapshot; identical observations consume no history. --saved and review apply --from-saved require the current verified generation. Earlier copies and historical verifications are each bounded to 32 per attempt; a failed save requires re-verification from the run. Legacy inspection warns about its writable snapshots; missing new-schema authority fails closed.\n"
                                 "A run prepared with --medium is also checked as a medium run: before anything is saved, the checks of qargi medium check NAME run on the spec as the returned series holds it "
                                 "(the patches of OUT, copied once and applied on the run's base commit as review apply applies them, in a throw-away clone of the registry's repository; never the clone's work tree), "
                                 "bound to the content hash the run was prepared with, and the output follows the refs lines with a line medium series: sha256 DIGEST of N patch(es) and one line, medium check: NAME: "
                                 "checked or not checked. A spec that is not checked (a failing gate, a series without the spec or with one that is no regular file, a work tree whose spec differs from the series', "
                                 "a medium whose content moved since prepare) fails the verify (exit 1) as a failing gate does, and records nothing; so does a saved output whose patches are not the series checked. "
                                 "A run without --medium, and --saved, run no medium check.")),
            "close": verb("Close a verified run whose patches you applied by hand (git am): it is no longer open", [("RUN_DIR", "dir")],
                          [opt("--applied-by-am", "the way the run was taken in: you applied its patches by hand with git am (the only way close knows; required)"),
                           opt("--at", "where git am put them: the branch, or the last commit it made (default: found by the content of the last patch, else the tip of agent/SLUG)", "BRANCH-OR-COMMIT")],
                          desc=("Marks the run in the lead's registry (closed: the time, closed_by: applied-by-am), never in the run directory, which a member can write; the files are kept. "
                                "The commit that the patches ended at is recorded with it, and the merges ask for the task check of the run from there (qargi review done), as after review apply; when none is found close says so. "
                                "A closed run is no longer listed as open or counted as applied and not merged by qargi lead compact-check and the compaction advice, no longer blocks "
                                "qargi feature finish and is listed by marshal status as closed; qargi local list shows closed in the APPLIED column. qargi local clean then removes it "
                                "without asking for an applied tip (its commits are taken as applied by hand); clean --applied removes it too. Refused for a run that has no passing "
                                "local verify (verify it first: close must not hide a failed comparison), a run whose ref comparison fails since that verify (close runs the refs check again), a read-only run, one applied with qargi review apply, "
                                "or a run already closed or cleaned. Close suggests merging a branch only while it points to this run's private applied tip. A marker alone gives no branch advice. "
                                "A hint to use qargi ref record --rewrite BRANCH OLD NEW --why ... requires the latest review:apply entry for that branch to match the private tip, identical trees and no recorded rewrite. Not available in a member run."),
                          examples=["qargi local close ./run --applied-by-am", "qargi local close ./run --applied-by-am --at feature/search"]),
            "reassign": verb("Free a run for a new agent when the one that worked in it is gone", [("RUN_DIR", "dir")],
                             desc=("For members that work in the lead's own session, on a runtime whose hook names the agent of a call: the first call that names a run ties the run and the agent to each other, "
                                   "and the guard then refuses the run to every other agent and every other run to that agent (member-run-owner). An agent that is resumed keeps its id and its run. When it is gone, "
                                   "this lets go of it: the next agent whose call names the run takes it, and the old one reaches no run until this one is cleaned. Nothing in the run changes. "
                                   "It also clears a damaged record of the run or of the agent that held it, and names each damaged record of an agent that stays, with what settles it (a directory in the place of one is removed by hand). Writes an audit line. qargi local clean forgets who worked in the run by itself. Not available in a member run."),
                             examples=["qargi local reassign ./run"]),
            "clean": verb("Remove a collected, verified run and its temporary directory", [("RUN_DIR", "dir", True)],
                          [opt("--discard", "drop the run on purpose, including untracked files and uncommitted tracked changes, once all of it is archived in <state>/runs-archive. Also drops a run whose output holds no manifest, whose commits were never merged or whose ref comparison fails (verify's outcome is printed as a warning)"),
                           opt("--applied", "clean every run under --scratch whose work is recorded applied (review apply) and merged into a branch other than agent/*; the others are kept and named, one line each (a warning precedes any legacy discard advice), and the exit status is 1 when an applied run was kept"),
                           opt("--legacy", "with --applied: the bulk, planned removal of the legacy runs (made by a qargi before the lifecycle) whose work is applied and merged: a plan and a token, then with --plan each run's out/ is archived to <state>/runs-archive/NAME.tar.gz, read back, and the run removed only if its clone passes inspection as clean; the archive excludes the clone. A run that is open (not applied, not merged), has a member alive or is not legacy is never touched"),
                           opt("--stale", "list the finished runs (RUN/verified or RUN/applied exists) under --scratch that are at least DAYS days old, from the run's start (a run with no start time is named as skipped); with --yes clean each of them by the rules below, and keep and name those clean refuses; a run still in progress is never listed", "DAYS"),
                           opt("--yes", "with --stale: clean the runs it lists (without it nothing changes)"),
                           opt("--orphans", "list the qargi-run.XXXXXX directories under /dev/shm (or QARGI_RUN_TMP) that no run of your registry names, and what killed verbs left in your state for runs that are finished (cleaned, or not in your registry), each with its age and whether it is named; a plan and a token, nothing removed. With --plan each is archived, then removed"),
                           opt("--days", "with --orphans: remove only the orphans older than DAYS days, and with nothing in them newer (default 2, at least 1)", "DAYS"),
                           opt("--plan", "with --orphans or --applied --legacy: the plan token printed by the same command without it; the token is enough. With RUN --discard: the token of the plan for a run that cannot be archived", "TOKEN"),
                           opt("--approved", "with --plan: your words, recorded in the audit log. Needed only to remove without an archive what could not be archived (RUN --discard, --orphans)", "WORDS"),
                           opt("--scratch", "with --applied or --stale: the directory the runs were prepared in; only the run directories directly under it are looked at", "DIR", "dir"),
                           opt("--timings", "print one timings: line with seconds for checks, removal and prune. Bulk cleanup adds registry and totals the phases of completed runs (runs=N). With --applied, merged reports time spent checking private applied tips, including negative results, separately from checks. With --legacy this includes planning and any rechecks before removal. It appears only when a merge check ran. Each run's clean_timings still includes merge time in checks")],
                          desc=("A run whose refs changed since its passing verify is kept as evidence (the rules of local verify). The refs are those of the run's own repository, whatever GIT_DIR and the like say (prepare and verify too); git's configuration, "
                                "also from GIT_CONFIG_* variables, still decides how origin is reached (url.X.insteadOf, credentials, a proxy). One more change is accepted by a plain clean, with --applied and --stale too, never by verify, close or --discard: "
                                "a local ref outside refs/heads, refs/tags and refs/remotes that the answer runs.owned_refs of today names, for a run prepared before you set it. It counts only while the answer of the run's own project equals the copy that "
                                "qargi project set recorded in your state. project unset, init, new, attach and remove take the copy away, and so do import and lead state import when they change the answer: set it again. A project with no id is approved nothing: run qargi project id PROJECT first. An edit of the file by hand only suspends "
                                "the approval, which counts again once the file says what you approved: withdraw it with qargi project unset PROJECT runs.owned_refs, or replace it with project set. Also needed: the project's repo.path is the repository of the run, and the run's record says that "
                                "qargi local run started its member and that it ended, and that it passed local verify after that. A run whose member your session started itself (an in-session agent, say) instead of qargi local run, and a legacy run, are never cleaned by it. "
                                "Clean trusts your state: without the member sandbox a member's own program runs as your user and can write the approved copies, the registry and the records of the runs in qargi's state, so clean and verify then rest on its good behaviour. "
                                "The patterns follow the rule of local verify, and one that names refs/heads, refs/tags, refs/remotes, refs/replace, refs/notes, refs/stash, refs/bisect, refs/original, refs/worktree, refs/rewritten, refs/qargi or refs/check-record, in any letter case, does not count here. "
                                "Clean prints one line with each pattern used and the number of its refs, and writes the former commit of each ref that was moved or deleted to the audit log (local:clean-refs). When such an answer is there and does not count, the refusal says why and names the command that approves it; when no pattern names such a changed ref, it says that one may: "
                                "find out first which tool writes the refs. qargi local verify never reads the answer of today, so it keeps reporting those refs as changed. "
                                "Clean refuses uncommitted tracked changes and non-ignored untracked files, even after apply and merge, during bulk cleanup and on resume. It reports both counts, including changes inside populated submodules. Empty uninitialized submodule directories are allowed. Unknown worktree state stops ordinary cleanup. "
                                "Preserve the work outside RUN and TMP first. Never run Git in a write member's clone. Retry after the clone is clean. Only an explicit clean RUN --discard can drop this work, with a warning and an audit log entry. A plain cleanup cannot resume as a discard. "
                                "Every form that removes something is the lead's: a member run is refused (member-lead-verb, exit 2) and gets the plans only. "
                                "--discard first archives the run to <state>/runs-archive/ID-DIGEST.tar.gz: what it returned, its clone with the commits and the uncommitted, untracked and ignored files, and the saved copies of its output. The archive is private, read back and compared before anything is removed, "
                                "and the output names it and the command that restores it; qargi never removes it. The run's TMP is not in it, nor its home (copies of sign-ins) and the bare copy of your repository. "
                                "What changes until the removal is not removed (clean-archive-stale, exit 1): run it again. When no archive can be made (more than 512 MiB, a file that cannot be read, a full disk), nothing is removed: the verb prints a plan with the reason and is refused (clean-archive-failed, exit 1), and --plan TOKEN --approved WORDS removes the run without one. "
                                "Lifecycle clean records ownership and atomically renames saved output and attempt state before recording cleaned in the registry and deleting them. Rerun clean after interruption; recorded deletion is idempotent even after partial marker or state removal. Unknown or replaced tombstones refuse cleanup. Cleaned registry rows remain as recovery evidence. "
                                "Clean of a lifecycle run writes an outcome receipt below <state>/attempts/.receipts/ before it removes anything, and the receipt stays when the run is gone "
                                "(docs/members-and-providers/verification-lifecycle.md describes it). When the receipt cannot be written, clean refuses (exit 3) with nothing removed and the run still usable, "
                                "and the message names the receipt and the cause; --discard goes on and warns that no receipt was written. A legacy run gets no receipt. "
                                "Prepare makes a private temporary directory for the run (TMP, on /dev/shm when it exists and the runtime's sandbox does not hide it) that the agent puts its test "
                                "sandboxes in; lifecycle clean removes it with the clone, the bare copy and the output only after private evidence and ownership authorization. Prepare records RUN and TMP directory identities and writes a generation token in TMP (.qargi-generation) that a launch checks (TMP must be a qargi-run.XXXXXX directory under /dev/shm or QARGI_RUN_TMP, or inside the run). Refused authorization preserves TMP, RUN and retained evidence. Interrupted cleanup uses owned tombstones and the lead registry, never RUN/tmpdir. A source replacement before staging, or missing prepare-time ownership evidence for a marked run, refuses. Once the original is proven staged or deleted, a replacement at its old pathname is preserved and reported while cleanup finishes the owned tombstone and exact registry row. An owned tombstone proves staging even before the phase commit. Internal TMP completion is recorded before RUN staging; recovery never traverses a replacement RUN to inspect TMP or tombstones beneath it. "
                                "Genuinely unmarked registered legacy runs without private lifecycle remnants retain warned ordinary clean and explicit --discard recovery. This weaker recovery proves no process quiescence or directory identity and creates no lifecycle authority: preserve wanted work and establish process safety first. Legacy TMP comes only from the registry and is removed on one file system only as a non-symlink qargi-run.XXXXXX directly under the real /dev/shm or configured QARGI_RUN_TMP parent, or RUN/tmp. Other TMP paths are left and named. Stripped markers with retained state, cleanup tombstones or saved lifecycle markers still refuse. "
                                "Before it removes OUT, clean copies every regular file there that is not part of the standard set (patches/, manifest.json, series.md, log.txt, run.bundle, report.md, report.md.previous, transcript, transcript.err; "
                                "a link is not copied) to <state>/runs-kept/<run id>/, at the path it has in OUT (for example a member's proposed-*.diff the lead still needs), and prints one line for each, "
                                "`kept PATH: copied to DEST`, once every copy has been made, then one line saying to delete <state>/runs-kept/<run id> when the files are no longer needed (qargi never removes it). "
                                "It does the same for every other generation of the output that it deletes with the run: the saved copy that verify makes (<state>/runs/<run id>/out, which a later verify does not refresh, so it can hold a file that OUT no longer has) and the copies of earlier attempts that the lifecycle retained (<state>/attempts/<run id>/aN.saved.K/out), and the copy that a save of verify cut off while it copied left (<state>/attempts/<run id>/save.stage/out, removed only after clean has kept what it holds). A file that only one of them holds is kept too, and the line names the generation (`kept PATH (saved copy): copied to DEST`, `(copy of an interrupted save)`). A name that has the same bytes in several generations is kept once; one that has other bytes in a generation is kept again, under the name and a dot and the label of that generation (proposed.diff.saved), and a clean never copies one generation over another (when that second name is itself a file of the output, clean refuses, naming it). "
                                "A file over 64 MiB cannot be kept, in any generation: clean refuses, naming it, its generation and its size, with nothing removed and no cleanup recorded (move it out of the directory the message names, or delete it, and clean again); with --discard it is a warning and the file goes with the run. "
                                "A clean that was stopped after it recorded its cleanup (<state>/attempts/<run id>.clean.json) is finished by the next clean RUN, which first keeps again, by these rules, what OUT (where the run is, or where the stopped clean moved it), the saved copy and the retained copies hold now (where the stopped clean moved them, also when it had begun to delete them) (a file added or grown since is not deleted unseen, and the limit applies), unless the record shows that exactly these contents were kept: it holds a digest of what was kept of each generation. It also holds each name below <state>/runs-kept/<run id> that a kept file went to, with the SHA-256 of its bytes: when the generations are as recorded but such a file was edited or removed there since, what is missing is kept again, under the next free name when the name holds other bytes (never over them). When it could not list them (kept_files null: a name not valid UTF-8, or a list too long to record), nothing proves that runs-kept still holds them, and the resume keeps every file again by these rules, also when the generations are as recorded (a file runs-kept holds with the same bytes is found kept already). "
                                "The record also carries whether the first clean was a --discard: a plain clean is never finished as a discard (--discard on its resume is refused, naming the plain clean), and a cleanup begun as a discard drops what it cannot keep of what has changed since only when its resume says --discard too: a plain resume refuses what it finds changed since that it cannot keep, as a plain clean does. Of what the digests show unchanged, a file the record lists as kept is kept again or the clean stops with nothing removed (resume with --discard to drop it), and a file the discard dropped still goes; a record that could not list the kept names (a name not valid UTF-8, or too many) counts every file as kept. The refusals of the resume of a plain clean do not offer --discard. A record made before side files were kept carries neither: everything is kept again, as the resuming command says. "
                                "A clean never copies over a file that <state>/runs-kept/<run id> holds already (kept by a clean of the run that was stopped or refused, or changed there by the lead since): one of the same bytes is kept already (`kept PATH: already in DEST`), and for one of other bytes the copy takes the next free name, the name and a dot and the label of its generation (proposed.diff.live), then that and .2, .3 and so on. "
                                "A copy that fails (a runs-kept that is a link, a full disk) leaves no partial file and stops clean with nothing removed, naming the file to take out of OUT before cleaning again and where the files copied so far are; "
                                "with --discard it is a warning and the discard goes on. Nothing else changes. "
                                "Write runs need a manifest (collect first). Ordinary cleanup of a read-only run requires exactly one nonblank regular report.md or NAME-report.md directly in OUT, with or without a manifest. A paired manifest must have a single name and a valid status consistent with the report, including on resume. A saved report alone does not suffice. "
                                "A read-only run can close with a plain clean when its report is present, its ref comparison passes, its clone holds no commit and retained lifecycle evidence does not require explicit disposition. Retained attempt history may require --discard even for a read-only run. Preserve its evidence first. Clean also refuses a run whose ref comparison fails (that is evidence); the lead's own moves that verify accepts "
                                "(a feature finish since the run was prepared, for one) are no change and are named in its output. It also refuses a run whose clone holds commits that were "
                                "never applied (review apply) or whose applied tip is on no branch but agent/* in the repository (feature merge first), so "
                                "finished work is not deleted by mistake. Clean checks HEAD and every local branch. Commits outside the trusted starting refs and verified source history keep the run unless you explicitly discard that individual run. This includes new work at HEAD after a merged apply. --discard deliberately bypasses these product and inspection checks; it never bypasses a held lock, and for lifecycle runs never bypasses ownership or quiescence. "
                                "Ownership outlives a reboot on btrfs, which gives a new device number at each mount: the run is cleaned when the recorded identity, or for a record without one all of the evidence, shows the same directory; otherwise the refusal says what differs and removes nothing. "
                                "It also refuses, --discard or not, a run whose review apply is running (the apply holds a pid lock in the lead's state, apply/RUN-ID.json.run); a lock whose process is gone does not block, and clean removes it. "
                                "A run cleaned with --applied needs a RUN/applied record and a repository path in the registry (a run of a repository URL is kept); --applied takes no RUN_DIR and no --discard. "
                                "A cleaned run keeps its line in the registry, marked cleaned: marshal status and handoff list it as cleaned, never as an open task. "
                                "--applied and --stale --yes work through many runs at once and do the repeated work once: the registry is read once, the refs of the repository and of its origin are asked once for all the runs "
                                "(the answer is the one of the moment the verb began), and a legacy run whose ref comparison fails is decided without a clean of its own. "
                                "A legacy run (made by a qargi before the lifecycle: its registry line has no lifecycle marker) that --applied keeps because its refs changed since it was prepared, or could not be compared, "
                                "is named in one line. Merge advice checks the private applied tip. If its merge is unconfirmed, inspect that commit before using qargi feature merge. Preserve a run with conflicting evidence. Archiving out/ excludes the clone. Confirm all processes have stopped, archive out/ and preserve wanted clone work outside RUN and TMP, or use qargi local clean RUN --discard, which archives the clone too. "
                                "--applied --legacy --scratch DIR is the bulk form of that command, a plan first: it lists the legacy runs under DIR that are applied and merged, with their sizes, and prints a token; nothing changes. "
                                "With --plan TOKEN it archives the out/ of each run (with its records, its bundle, the saved copy in the state and its registry line) to <state>/runs-archive/NAME.tar.gz, "
                                "reads the archive back in full and checks its size and its list of files against the run's files, then removes the run as clean RUN --discard does, except that it keeps a dirty or uninspectable clone and its run. An archive that is there already is "
                                "reused when it matches and never replaced when it does not (that run is kept), and a run whose archive cannot be made is kept. A run that is not legacy, is not applied or not merged (open work), "
                                "is of a repository URL, or has a runner or a member alive (its dispatch.json, or a process that carries QARGI_MEMBER_RUN for it) is not in the plan and is never touched; each run is checked again "
                                "when the plan is applied, and the removal is in the audit log. A member cannot run it (it is a lead verb, and a coordinator label refuses --legacy); --legacy is for --applied only. "
                                "--stale DAYS --scratch DIR is a plan first: it prints each finished run older than DAYS days and changes nothing; with --yes each is cleaned exactly as clean RUN would, "
                                "so a stale run whose commits were never applied or merged is kept and named (exit status 1), never dropped. It is refused without --scratch, "
                                "takes no RUN_DIR, no --applied, no --legacy and no --discard, and --yes is for --stale only. "
                                "A run whose directory is gone (a reboot, or removed by hand) is the registry's record and the saved copy alone: clean RUN drops both once "
                                "the saved work is applied and merged, and refuses otherwise; clean RUN --discard deliberately drops their evidence; lifecycle runs remain subject to ownership and quiescence, while legacy recovery proves neither. Missing legacy RUN recovery leaves TMP as an orphan. --stale counts such a run by "
                                "the start time of its record, and with --yes keeps unapplied saved work; retained lifecycle evidence without a current copy requires explicit discard. "
                                "When the applied branch is not merged because you rewrote it by hand (its tip is not the review:apply tip in your ref journal, the trees are the same and no rewrite is recorded), "
                                "the refusal also names the fix, with the branch and both tips filled in: git branch -f BRANCH OLD, then qargi ref record --rewrite BRANCH OLD NEW --why ...; clean then follows the rewrite. "
                                "When the refusal for an OUT with no manifest finds no report either, it names the likely cause too: a runtime can refuse the member's write tool for a report file, "
                                "so the files never reached OUT; follow the selected runtime's output rules, returning the report as the final message when writes are unavailable. "
                                "--orphans is for what no run owns: prepare makes a qargi-run.XXXXXX directory under /dev/shm (QARGI_RUN_TMP moves it) for each run, and clean RUN removes only the one your registry names for that run, "
                                "so a prepare that failed halfway, a dropped record or a replaced state directory leaves one behind. --orphans lists every such directory with its age (from its modification time) and says whether a run of "
                                "the registry names it, live or not; a link and a file are named and left. Only the registry of this state directory is consulted: the runs of another state directory "
                                "on the host (another QARGI_STATE or QARGI_HOME) are not, so their directories look orphaned once they are older than --days; check the age and the directory before you apply. Without --plan it prints the plan and its token and removes nothing. "
                                "With --plan TOKEN it removes only the directories that no registry names, that are older than --days (default 2, at least 1) and have nothing in them newer; "
                                "each is checked again at the moment of removal, a directory that appeared or changed since the plan makes the token stale, and the removal is in the audit log. Each is archived in <state>/runs-archive first, as --discard does; one that cannot be archived is kept, unless --approved brings your words. "
                                "A named directory is never removed by it, whatever its age. "
                                "It also lists what a killed verb left in the state directory, under the same age rule and the same plan: the temporary directories of review apply "
                                "(apply-in.*, apply-wt.*) and of its take-in scrub (scrub-wt.RUN-ID.*), what a save of local verify left beside the saved copies (runs/.save.*, runs/.retired.*), "
                                "and the temporary files of a publication cut off in a saved copy (runs/RUN-ID/.refs.before.pub.*, .applied.pub.*, .verified.pub.*). Each is removed only when "
                                "the run whose id is in its path is finished (cleaned, or not in the registry); one of a run that is not cleaned is kept, and so is one whose name carries no run id, "
                                "except an apply-in.* or apply-wt.* directory, which is removed once it is old enough. A link at the state's runs/ is named and nothing through it "
                                "is listed, and a file or a directory of runs/ whose modification time changed since the plan is kept at its removal. It takes no RUN_DIR, --applied, --legacy, --discard, --stale, --yes or --scratch; --days is for it only. "
                                "A clean marks the run's record cleaned and removes its saved copy. "
                                "It records the seconds of each phase in the run's line of the registry (clean_timings: checks, which include the comparison of the refs, removal, prune), which stays after the run is gone (a legacy run whose directory is already gone has its line dropped by clean, so nothing is recorded for it); --timings prints them."),
                          examples=["qargi local clean --applied --scratch /tmp/scratch", "qargi local clean --applied --legacy --scratch /tmp/scratch",
                                    "qargi local clean --applied --legacy --scratch /tmp/runs --plan TOKEN", "qargi local clean /tmp/scratch/qargi.ABC123 --discard",
                                    "qargi local clean --stale 14 --scratch /tmp/scratch", "qargi local clean --stale 14 --scratch /tmp/scratch --yes",
                                    "qargi local clean --orphans --days 3", "qargi local clean --orphans --days 3 --plan TOKEN"]),
            "report": verb("A read-only member's own way to write its report: standard input, or a file under OUT, as RUN/out/report.md with a minimal manifest.json", [("RUN", "dir", True)],
                           [opt("--findings", "write RUN/out/findings.md instead of report.md"), opt("--from", "read the report from this file under OUT (a relative name is relative to OUT) instead of standard input", "FILE", "file"),
                            opt("--force", "replace a report that is there already")],
                           desc=("For a read-only run whose member's file tool is refused for a report file: the member writes its text with its file tool under another name in OUT (draft.txt) and runs this verb itself, "
                                 "with the RUN_DIR of its task block, so the report reaches OUT without shell text (echo, heredoc). The report is read from a regular file under OUT (--from) or from standard input (qargi local report RUN < report.md); "
                                 "a link, a path that leaves OUT, a file over one megabyte and an empty report are refused. A report that is there already is kept unless --force. "
                                 "When OUT has no manifest.json one is written (status BLOCKED if the first nonblank line says BLOCKED, otherwise DONE, the run's base branch and commit, commits [] and the report in artifacts); an existing manifest is kept and an explicit status conflict refuses publication. "
                                 "Prints what it wrote and the qargi review check command to run next; the check, not this verb, decides whether the report has the required form. "
                                 "It is not review save, which is the lead's and stores a member's final message: it works in a read-only run that the lead's registry names, only inside that run's OUT, "
                                 "and with the member mark set (qargi local run) only in the member's own run. A build run is refused (its product is patches). "
                                 "findings.md is not a report review check reads: it is for a member that writes its findings apart from the report.")),
            "list": verb("List the local runs: role, slug, age, whether applied and merged", [],
                         [opt("--scratch", "the directory the runs were prepared in (default: the runs of the registry that still exist)", "DIR", "dir"),
                          opt("--actor", "only the runs recorded under this coordinator label: the whole label, or a prefix that ends at a colon (<lead-id>:coord:<feature>: lists every coordinator of a feature; a lead identity may hold colons, so a prefix can also match the labels of a lead whose identity begins with it, and the whole label is exact); a run prepared without a label matches none", "ID"),
                          opt("--feature", "only the runs of this feature: the one a labeled prepare recorded, else the one the run's base feature/NAME names", "NAME"),
                          opt("--lanes", "instead of the runs: each lane (the lock file beside a sign-in that member runs of the stored projects share), whether it is held, by which lead and run and for how long, and the runs waiting for it; takes no other option but --json"),
                          opt("--json", "one document of the draft kind qargi-local-list instead of the text (qargi help json qargi-local-list); with --lanes, the lanes instead of the runs, under the key lanes of the same kind; the filters apply as they do to the text")],
                         desc=("Read-only. With --lanes it lists the lanes instead of the runs, one line for each lock file the runtimes of the stored projects declare (a plain sign-in link, or a private one that declares a refresh): RUNTIME, LOCK, STATE (free; held; held, member alive, runner gone; unknown) and HOLDER (the lead, run, kind and age from the lane record beside the lock), then one line for each run waiting for it in the order it began to wait. The lane is held when the lock is, not when a record says so, so a record left by a run that was killed is not a holder: /proc/locks is read by the device and inode number and, where it cannot decide (the device it names cannot be compared with the one stat names, as on btrfs; no entry of the lock in a container or another pid namespace of its own, where the kernel leaves locks out; /proc/locks unreadable), the lock file is probed for a moment with a shared flock that does not wait and is let go at once (a run that comes at that very moment tries the lock again a few times, also with --wait 0, so a probe refuses no run); the state is unknown only when the lock file cannot be opened. The record and the waiters' files are advisory, the lock is the authority. It takes no sign-in lock and no lifecycle lock, and does not wait for a run that is under way. "
                               "One row per run: ROLE, SLUG, AGE, APPLIED (RUN/applied exists: review apply ran; closed for a run closed with close --applied-by-am), MERGED (the applied tip is on a branch other than agent/*; ? for a run of a repository URL), STATE and RUN. "
                               "STATE is display only, derived from RUN/dispatch.json and a check of the runner process (its pid and start token; nothing is signalled): prepared (no dispatch.json: an in-session run, or one local run has not started), "
                               "waiting (the runner is alive and waits for the lane or the lock of a refresh: waiting_since is in its record), running (the runner is alive and does not wait; the member runs, or the runner is making ready), "
                               "ended (the run finished, or its runner is gone: a runner killed with SIGKILL), unknown (the record cannot be read, the runner cannot be compared with a process, or the directory is gone). "
                               "A run started with --wait shows waiting only once the lane is taken: it is not recorded before. "
                               "--json prints the draft kind qargi-local-list (one row for each run: run, role, slug, age_seconds, applied, merged, runtime, state, lock_wait_s, repo_path_lead_stated, directory_gone, saved_copy); "
                               "lock_wait_s is the whole seconds the runner waited for a lock (the dispatch.json lock_wait_s, rounded up) and repo_path_lead_stated the repository path the lead's registry recorded, never read from the run directory. "
                               "A project with extra runtimes (models.extra_runtimes.local) has a RUNTIME column before RUN (- for a run prepared before it had any) and, after RUN, model=M (requested at prepare, not confirmed) or (requested at prepare, override verified) for a run that asked for a model: no runtime reports which model answered, so the wording says requested, and override verified only when the runtime's per-dispatch model override is verified. "
                               "A run prepared under a coordinator label (qargi help coordinator) carries two more fields after RUN, actor=LABEL and feature=NAME, and so does every row when --actor or --feature is given (- for none). "
                               "Both options together are an AND; both are lead-side filters on what the registry recorded, never on a file of the run directory. "
                               "It is the list that qargi local clean --applied --scratch DIR acts on. A directory is a run only when the lead's registry names it (a directory a member makes beside its own run is not one), "
                               "and the AGE is ? when the run's started file is not a number. A run of the registry whose directory is gone and that clean did not remove "
                               "is listed after the others as directory gone, with its saved copy. For a read-only run the listing gives local verify --saved and review check --lead. For a patch run it gives review apply --from-saved.")),
        },
    },
    "review": {
        "summary": "Check what an agent returned and put it on a task branch",
        "scripts": ["review_check.py", "review.sh", "feature.sh"],
        "verbs": {
            "check": verb("Check what a run returned: numbered patches, messages, manifest, groups", [("OUT", "dir")],
                          [opt("--allow-empty", "accept a manifest with no commits (a team member that was blocked or had nothing to change)"),
                           opt("--lead", "read a report whose verdict is revise on purpose (the lead taking in a review): exit 0 and the verdict line printed; without it that verdict is exit 1")],
                          desc=("Structural inspection of unsuccessful-attempt output is diagnostic, not acceptance; verify and apply refuse it. Verify, check and apply refuse OUT changed since acceptance; re-prepare for revised external output. "
                                "Save staging uses a private directory with recorded device, inode and prepared identity. Reconciliation recovers only that owned stage; unowned or replaced stages are preserved and refused, and historical .save.* paths are never adopted. Retention bounds count copies, not bytes. "
                                "An unfinished apply marked started refuses resume, clean and discard even after its shell dies: Git or a hook may still be alive. Preserve the worktree and record. An apply marked built can finish bookkeeping after its owner exits. Apply scrubs the private patch copy; a previous check cannot authorize replacement bytes. "
                                "Stale cleanup preserves retained generations without a current copy; only explicit discard drops that evidence. Historical lead-owned runs directories are tightened to mode 0700 on save. "
                                "OUT is the member's output directory (RUN_DIR/out); the patches are read from OUT/patches only, where review apply reads them. "
                                "Given a run directory instead (no patches or manifest.json in it, an out directory in it), it checks RUN_DIR/out and notes that it did. A directory named out is already OUT. A linked OUT is refused. Read-only runs require a report even with --allow-empty or status BLOCKED. "
                                "Refuses a commit without a message body and a manifest that does not match the patches. "
                                "For a run of a project with extra runtimes (models.extra_runtimes.local) one line, runtime=R model=M (requested at prepare, not confirmed) or (requested at prepare, override verified), comes first, from the lead's registry and never from a file of the run directory; a report from a codex-style runtime says which model was requested, not which answered, and none is printed for a run prepared before the project had extra runtimes. "
                                "Area-count heuristics emit advisory warnings for a single wide patch or a dominant wide patch in a series. Reviewers must substantively assess commit cohesion, including supporting tests, docs and changelog. "
                                "Source acceptance requires independent review of concrete changes and dependencies. Reject semantically mixed work with concrete evidence. Keep one patch per actual commit and meaningful buildable commit boundaries. "
                                "A report-only run (a review) has no patches: it needs exactly one regular UTF-8 report of at most 1 MiB directly in OUT (report.md or NAME-report.md, including review--report.md for a team) that has a Findings section and whose last non-empty line is "
                                "`verdict: accept` or `verdict: revise`, and the manifest.json (PREFIXmanifest.json) beside it; a missing manifest, status conflict or missing verdict line fails, a missing Checked section warns. "
                                "When local run packages the read-only report, the secret scan it recorded in RUN/dispatch.json must pass and the report must quote the matching SECRET_SCAN= line under Checked. The saved report-scan.json binds the pass to the report, manifest, prepared base and accepted generation. Missing or conflicting evidence fails the check even with --lead. "
                                "A report whose verdict is revise (the reviewer asks for changes) is exit 1 with a plain line on standard error that names the verdict, so a script or a DONE check never takes it for a pass; "
                                "--lead is the lead reading that verdict on purpose: it keeps exit 0 and prints the verdict line. Any other verdict word behaves as before. "
                                "A patch, or a touched_paths entry of the manifest, outside SCOPE fails: SCOPE is the SCOPE line of RUN/task.md (beside OUT) when it records one, else the manifest's scope[]. "
                                "A patch file is read as git am reads it, its body decoded (base64, quoted-printable) before its paths are read; a file that is not a mail in mbox format (git format-patch output; an StGit series, for example, names other files), a patch whose file names cannot be read and a path with a `..` component fail. "
                                "In the lead's check of a run of its registry the paths qargi review widen added count as inside SCOPE, and each such record is printed (scope widened by WHO at WHEN: added PATHS; why: TEXT); a path inside SCOPE only through such a path fails when it lies in a location the guard protects (a project's installed skills or agent definitions). "
                                "A manifest whose done.command is not the DONE line that ends RUN/task.md (the check the lead set) fails, with both commands named. A series of patches, or a run with no commits, whose manifest says DONE fails without a done.command and a done.exit_code of 0: a DONE carries its proof, in a directory of qargi collect too. Not held to that are a BLOCKED manifest, a report-only run (the lead's manifest of a review claims no check) and a run prepared without a task block. A write run is never report-only: the class is the one in the lead's registry, else RUN/class, and a report beside no patches does not change how such a run is checked. Without --allow-empty it fails, and the reason names the report. A task block that does not end with its DONE line (an older or hand-written layout) fails with that cause, for a report-only run too: re-prepare the run. "
                                "Commits dated within two minutes of each other (made in one batch at the end) warn: explain the warning in the report. "
                                "A missing or skipped secret scan is a failed check: unless the manifest says BLOCKED, a secret-scan gate (named secret-scan, secret scan or gitleaks) fails when it is no pass of qargi secret-scan (result pass, exit_code 0 when given, a verdict_line that starts secret-scan pass), not run included. "
                                "So does the manifest of a write run (RUN/class not read-only, RUN/ability not review, or no class file) that returns patches or no commits with no secret-scan gate at all; a report-only run is not held to it. "
                                "The gate is a claim, and the check runs the scan itself: unless the manifest says BLOCKED, a series with patches of a run local prepare made (RUN/refs.before beside OUT, as review apply requires; an OUT beside none gets a NOTE that no scan ran) is applied with git am --3way --keep-cr on the run's base commit (BASE_SHA of the task block; for a run with none, the commit RUN/refs.before records for its base branch) in a throw-away clone of the run's repository (the registry's, else its project's, else RUN/bare.git, else RUN/repo.path), and the commits made are scanned with qargi secret-scan under the allowlist of the run's project (PROJECT of the task block, else the lead's registry, else for a run of a URL the one project whose repo.url it is, else the stored project of the repository). A scan that fails, and one that cannot run (no base commit, no repository that holds it, a patch that does not apply, gitleaks missing), is a FAIL line with the verdict line, whatever the manifest says; a passing scan prints its verdict line. qargi review apply runs the check first, so it applies no series this scan has not passed. The commits it makes are new ones, so a finding pinned by commit in the allowlist does not allow a finding of a returned series; only a key entry does. "
                                "Prints OK, WARN or FAIL lines and a summary; exit 1 when any line is FAIL (warnings alone exit 0). "
                                "When the run is in the lead's registry and the project declared a take-in scrub, a series that passes is then scrubbed: the answer review.scrub (a command line or a list of words) "
                                "runs in a throw-away checkout of the applied series (the run's base commit, then every patch with git am --keep-cr), with the range in QARGI_SCRUB_BASE and QARGI_SCRUB_TIP, and the answer "
                                "review.trailer_policy reject fails any commit whose message has a Co-Authored-By or Generated-with trailer (none, the default, checks nothing). One more line says scrub: ok, or "
                                "scrub: FAIL and the first lines of the output (scrub: not run when the series check failed), and a failing scrub exits 1. The checkout is a shared clone, so no branch, tag or worktree entry "
                                "is made in the repository. Both answers are the run's own copy taken by local prepare; with neither set nothing changes. A member's guard refuses setting them, and a member's own check (the member mark that local run sets is in its environment) does not run the scrub: it says scrub: not run (a member's check; the lead's check runs it) and does not fail.")),
            "save": verb("Store the final message of a read-only run (standard input) as RUN/out/report.md, with a minimal manifest.json", [("RUN", "dir", True)],
                         [opt("--force", "replace a report.md that is there already")],
                         desc=("For a read-only run (review, advisor, auditor) whose member could not write its report with a file tool: the member puts the whole report in its final message and the lead "
                               "stores that message, so no shell text is involved. The message is read from standard input (qargi review save RUN < message.md) and written as RUN/out/report.md; "
                               "The message is limited to 1 MiB including its final newline. An explicit status conflict with an existing manifest refuses publication even with --force. A report.md that is there already is kept unless --force. When OUT has no manifest.json one is written: status BLOCKED if the first nonblank line says BLOCKED, otherwise DONE, the run's base branch and commit, commits [] and the report "
                               "in artifacts (a manifest the member wrote is kept). Prints what it wrote and the qargi review check command to run next; the check, not this verb, decides whether the report has the "
                               "required form. Refused for a directory that is not a run in the lead's registry, for a run that is not read-only (a build run returns patches), for a run directory or OUT that is a "
                               "link, for an empty message, and from a member (the guard refuses the verb; so does the verb itself when the member mark is set).")),
            "apply": verb("Apply a collected, checked run to a task branch of the repository", [("RUN_DIR", "dir", True)],
                          [opt("--project", "the project the run was prepared for (default: that one, from the lead's registry); another project is refused", "PROJECT", "project"),
                           opt("--branch", "the branch to create (default agent/<slug> of the run)", "BRANCH", "branch"),
                           opt("--from-saved", "apply the copy local verify saved of a passed run whose directory is gone (ID: qargi.XXXXXX), with the same checks", "ID")],
                          desc=("The project is the run's: the one local prepare recorded in the lead's registry, so the verb gives the same answer from any directory, inside another project's checkout or in none, and with or without QARGI_PROJECT. "
                                "--project must agree with it: another project is refused, naming both, and nothing is applied. A run whose registry line names no project (its repository was in no stored project when it was prepared) is refused "
                                "unless --project is given, and the repository of the run is still checked against the project's; a run that names a project with no stored answers is refused naming it; "
                                "a directory the registry does not name is refused by the registry's message when no project can be had from --project or from here. "
                                "Refuses a run applied already or closed (local close --applied-by-am), and unless review check passes for RUN_DIR/out (warnings allowed) and local verify accepts the run (a refs-changed result "
                                "prints the diff). Only a series whose manifest says status DONE (that string, exactly) is applied: review check passes a BLOCKED manifest, the honest record of a failed task, "
                                "but apply refuses it (exit 1, code apply-not-done, nothing applied), as it does a manifest with another status or none; it asks the run's OUT (the saved one with --from-saved) before local verify "
                                "(stage before-verify) and the copy local verify saved, whose answer decides, after it (stage after-verify: the run stays verified). "
                                "After an interruption, preserve the worktree and private record. Retry a built apply only with the matching tip and collection. A lifecycle start refuses recovery because Git children may still be active. For a legacy start, establish process safety first. Retry requires an absent branch or the run's clean temporary checkout at the recorded base. Preserve any advanced branch for manual inspection. "
                                "Creates the branch at the commit the run's base branch had when the run was prepared and applies every patch "
                                "of out/patches in order with git am --keep-cr (a line that ends in CRLF keeps its CR, so every file is the member's byte for byte), in a temporary worktree of the project's repository: your checkout is never touched and no "
                                "other ref changes. The committer is the one the repository has configured, else the author of the patches. "
                                "The author of every applied commit is reset to the lead's: the answer git.author ('Name <email>'), else the repository's user.name and user.email "
                                "(with neither, the member's author stays and the output says so); the answer review.keep_author true keeps the member's author instead. The date "
                                "stays, history already applied is not rewritten, and the member's author is recorded in the ref journal and the audit log, not in the commit. It refuses a "
                                "branch that exists; a patch that does not apply removes the worktree and the branch and names the patch. On success it prints "
                                "the commits and the next commands, and records branch and tip in RUN_DIR/applied and the branch in the run's ref snapshot, so "
                                "local clean still accepts the run. --from-saved ID applies from <state>/runs/ID instead (refused while the run directory exists): review check "
                                "of the saved OUT, local verify --saved ID, the registry's repository, slug and base, and the record in the saved copy, so it is applied once. "
                                "When the run's project declared a take-in scrub (review.scrub, review.trailer_policy), apply runs it too, before anything is made, unless a passing review check recorded the same "
                                "series (the patches in order and the declared scrub): then it prints the one line scrub: skipped (review check passed it for this series). A series changed after the check is scrubbed "
                                "again; a failing scrub (scrub: FAIL and the first lines of the output) refuses the apply and nothing is applied. The record is the lead's, in its state directory. "
                                "A call with the member mark (QARGI_MEMBER_RUN) is refused (apply-lead-only, exit 1, nothing applied): a member reports its output and the lead applies it. "
                                "The last step is the task check, qargi review done, and the exit status is its own: 0 pass, 1 fail, 3 no verdict; the branch is made and stays in each case."),
                          examples=["qargi review apply ./run", "qargi feature merge search agent/fix-names", "qargi local clean ./run"]),
            "done": verb("Run the task check: the --done command of a run, in a sandbox, on the tip of its task branch", [("RUN", "dir", False)],
                         [opt("--branch", "instead of RUN: the task branch that no run stands behind (cloud work, or made by hand); or any branch but a long-lived one, to run a check on it that failed in its work before", "BRANCH"),
                          opt("--done", "the check, one command line: for such a branch, for a run that has none, or in place of the one the run has", "COMMAND"),
                          opt("--why", "with a check that is replaced, and with --branch after another command failed: the reason, one line of at most 500 characters", "TEXT"),
                          opt("--at", "run the check of RUN at this branch or commit, which contains the work of the run: where a rework of the task ended. With --done and --why the check is replaced there", "BRANCH-OR-COMMIT"),
                          opt("--project", "with --branch: the project (default: the one of the current directory)", "PROJECT")],
                         desc=("review apply runs this check as its last step; run it by itself after an interruption, or after you added a commit to the task branch. RUN is the run directory, or its "
                               "name (qargi.XXXXXX) when the directory is gone. The command is the one local prepare recorded in the lead's registry. It runs on a clone of the commit, with no network, an empty home directory "
                               "and the tools that the sandbox profile of the project shows (task_check.sandbox); docs/flow/task-check.md says how a check is made to run there. "
                               "The verdict is stored for the tree, the command and the sandbox profile: a second run prints it and starts nothing, so a fail stays until the branch has other content. "
                               "Every branch agent/SLUG needs a pass to be merged; one with another name that holds no run is merged with a note. For one that no run stands behind, --branch and --done name its check; --done alone names the check of a run that was prepared "
                               "before the task check existed. With --why it replaces the check of a run: the old command, the new one and the reason are kept in the registry and the record, and feature merge and the plans of "
                               "feature finish and release finish show them; such a feature finish takes the owner's words. After a check failed, another command does not stand in for it on the same content (task-check-kept): commit a fix first. "
                               "A failure belongs to the content: feature merge, review merge, feature verify, feature finish, release verify and release finish refuse a commit whose files a check failed on, whatever run or branch brings it, until the same "
                               "check passed on it or on a later commit; the refusal names the command, which takes a feature branch too. When the rework of a failed task came as another run, --at runs the check of the first run, unchanged, where its work now is: a pass there clears it. A check that is itself wrong is replaced there: --at with --done and --why. "
                               "A check that is the test_command or a declared gate of the project, as the same text, waits its turn in the queue of the whole-suite runs (qargi suite status); any other starts at once. "
                               "Exit status: 0 pass, 1 fail, 2 a PATH that a file of the task could be found in or that leads through /proc (task-check-path), 3 no verdict (stopped, or no working sandbox: nothing is stored and it can be run again). feature merge and feature finish ask for a pass. Not available in a member run."),
                         examples=["qargi review done ./run", "qargi review done qargi.Ab12Cd", "qargi review done qargi.Ab12Cd --at agent/fix-names-2",
                                   "qargi review done qargi.Ab12Cd --at agent/fix-2 --done 'test -e a.txt' --why 'a wrong name'", "qargi review done --branch agent/fix-names --done 'make test'",
                                   "qargi review done ./run --done 'make unit' --why 'the first command named a suite that is gone'"]),
            "merge": verb("Merge a checked task branch into the one long-lived branch of a plain project, on this machine only", [("BRANCH", "branch")],
                          [PLAN, APPROVED, opt("--project", "the project (default: the one of the current directory)", "PROJECT", "project")],
                          desc=("For a project whose methodology has no features (docs/flow/plain.md); in a git-flow project feature merge does it. BRANCH is a task branch agent/SLUG that contains the tip of the "
                                "long-lived branch: no whole-suite run follows, so what is merged has to be what the task check ran on (review-merge-behind otherwise). Its run must have a passing verify and its content "
                                "a passing task check. Without --plan it prints the commits, their files and the plan token; with the token and the owner's words it makes a --no-ff merge and records it in the ref journal. "
                                "Nothing is pushed and no file of yours is touched: a clean qargi worktree of the branch follows, and a branch that is checked out elsewhere is refused with the commands that free it."),
                          examples=["qargi review merge agent/first-note", "qargi review merge agent/first-note --plan TOKEN --approved \"...\""]),
            "widen": verb("Accept paths outside the SCOPE you set at local prepare: a recorded widening that review check and review apply honour", [("RUN_DIR", "dir", True)],
                          [opt("--scope", "a path to add to the run's SCOPE: relative, written out (a file or a directory, no pattern), with no space or comma, and no . or .. component (repeat for several)", "PATH"),
                           opt("--why", "the reason, one line of at most 500 characters (required, not empty): it is recorded and printed with every check of the run", "TEXT")],
                          desc=("For a run whose review check fails on a path outside SCOPE because the SCOPE you gave local prepare was too narrow. One record (at, by: QARGI_LEAD or "
                                "the user name, the old and the new scope, the added paths, the reason) is appended to the run's line of the lead's registry and to the audit log; RUN_DIR/task.md "
                                "and the member's manifest are never written. Then review check and review apply (also --from-saved) take the added paths as inside SCOPE and print one line per "
                                "record: scope widened by WHO at WHEN: added PATHS; why: TEXT. It only adds: a path inside the scope already is named and not added, and none left to add "
                                "is refused. Refused, with nothing changed: from a member (the guard refuses the verb; so does the verb for the member mark and from a directory in a run), "
                                "for a directory the registry does not name, a read-only run, a run closed, cleaned, applied or with an apply started, a run whose task block records no SCOPE, "
                                "a path with a pattern, absolute or with a . or .. component, one with a .git component, one that is inside a location the guard protects (a project's installed skills "
                                "or agent definitions), names one or the directory above one by name, or holds one in the run's base tree, and an empty --why. A directory that is "
                                "accepted can still not take a new protected location: review check fails a path of the series (either side of a rename, or a touched_paths entry) that is "
                                "inside SCOPE only through a widened path and lies in a location the guard protects. "
                                "A member's own review check does not read the record: its check still fails on the path."),
                          examples=["qargi review widen ./run --scope docs/usage.md --why 'the docs page describes the changed flag'", "qargi review check ./run/out"]),
        },
    },
    "secret-scan": {
        "summary": "Scan commits or a tree for secrets with gitleaks and check each finding against the project's allowlist",
        "desc": ("Runs gitleaks over the commits of a range (--range A..B), one commit (--commit C) or a directory (--tree DIR), and passes only when every finding "
                 "is allowed. The repository of --range and --commit is the one around the current directory. gitleaks always runs with --redact=100, the "
                 "rules of lib/secret-scan/gitleaks.toml alone (the default rules of gitleaks 8.30.1 without gitleaks' global allowlist, which skips lock files, "
                 "images, node_modules and vendored directories, and without the per-rule allowlists by path or by an open pattern; the file says what "
                 "was kept and why; a .gitleaks.toml of the repository and the built-in default are not read), with one exception added: the rule generic-api-key "
                 "ignores a line only when it is exactly a Go module checksum line (module version[/go.mod] h1:<43 base64 characters>=, the base64 of a sha256) in a file named go.sum, in any directory. "
                 "Anything else in a go.sum is still scanned, a checksum line in a file of another name is too, and every other rule reads a go.sum whole. "
                 "--ignore-gitleaks-allow (an inline gitleaks:allow allows nothing) "
                 "and its JSON report in a private temporary directory (mode 700, removed afterwards). Every git the scan runs reads with replace refs off "
                 "(GIT_NO_REPLACE_OBJECTS=1), so a replace ref cannot change the commits, parents or blobs it reads. Commits are scanned in a bare clone made with --shared in that "
                 "directory, so no file of a work tree and no configuration of the repository takes part; a tree is scanned in place, and a tree with a "
                 ".gitleaksignore at its top fails without a scan, since gitleaks would honour it. In tree mode a path under DIR that cannot be read (a directory that cannot be listed, a file "
                 "that cannot be opened) fails the scan and is named, since gitleaks passes over it with no error; symbolic links are not followed and other kinds of file are not opened, as gitleaks reads none of them. "
                 "A file under DIR that gitleaks dir passes over unread although it can read it, again with no error, fails the scan too, named with the reason: "
                 "a file whose name holds an extension an archive format claims (.tar, .zip, .gz, .bz2, .xz, .zst, .7z, .rar, .br, .lz4, .sz, .s2 or .zz anywhere "
                 "in it, or the extension .lz or .mz), and a file whose first bytes, or the first bytes of a chunk gitleaks reads before the first newline, are "
                 "those of an application type (a PDF, a zip, a gzip, an executable, a font, an office document, ...), whatever its name, a text file that starts "
                 "as one does included. The scan of the commits that hold such a file (--range, --commit) reads it as text. A repository with a graft file that is not empty "
                 "(.git/info/grafts, or the one in the common git directory) fails the scan of commits, --range and --commit, without a scan, since a graft changes the parents git reads and could hide an octopus merge. A merge commit is read as its remerge diff (git log "
                 "--diff-merges=remerge, git 2.36 or later; an older git, or one whose version cannot be read, fails the scan of commits): what it holds beyond the automatic merge of its two parents, a conflict resolution or a file added "
                 "while the merge was open, so content that exists only in a merge is scanned; the commits it brings in are scanned in a range that holds them, "
                 "and a pinned finding of one of them is not found again at the merge. A range or a commit that holds an octopus merge fails without a scan "
                 "(git shows no remerge diff for one). The git log gitleaks reads the commits from is run first with the same options and commits (and "
                 "--max-count=0, no walk), and one that fails fails the scan, since gitleaks only logs a git log that fails and reports nothing found; "
                 "for the same reason anything gitleaks writes on standard error fails the scan, in every mode. "
                 "The allowlist is project data kept outside the repository: --allow FILE, else CONF/secret-scan/PROJECT.allow, where PROJECT is --project, else the "
                 "stored project of the repository (the one whose repo.path is the scanned repository or a linked worktree of it; in tree mode DIR's "
                 "repository). With no stored project the allowlist is empty, so nothing is allowed, and a note on standard error says so: the name of "
                 "the directory never chooses an allowlist. A default file that does not exist is an empty allowlist; a FILE named with --allow must exist. One entry a "
                 "line, # comments: 'key PATH SHA256:FINGERPRINT SHA256HEX' allows a finding of the private-key rule in exactly that repository path, and only "
                 "when the bytes of the file (the blob at the finding's commit, or the file in DIR) hash to SHA256HEX and ssh-keygen -lf prints FINGERPRINT for "
                 "them, checked every time; each key entry is also checked when gitleaks finds nothing (it sees only the lines a commit adds, so a key changed in place "
                 "may give no finding): the blob at every scanned commit that changes PATH, or the file in DIR, must match, else it is listed as a finding of the "
                 "rule key-entry-mismatch (line 0). 'finding COMMIT:FILE:RULE:LINE' allows the one finding with that exact gitleaks fingerprint (a pinned historical "
                 "finding; it never matches in tree mode). Nothing broader exists: no path glob, no rule disable, no inline allow; any other line makes the "
                 "allowlist malformed. "
                 "The last line of standard output is the verdict: 'secret-scan pass N commits, K allowed' ('tree' in place of N commits for --tree), "
                 "'secret-scan fail N commits, K allowed, U not allowed: RULE FILE COMMIT LINE; ...', or 'secret-scan fail: REASON' when the scan did not run "
                 "or its result cannot be trusted. A finding is never shown with its secret. Exit 0 pass; 1 fail: a finding that is not allowed, gitleaks missing "
                 "from PATH or older than 8.27.0 (a scan that did not run is a fail, never a skip), a gitleaks error, anything on its standard error or a report that cannot be read, "
                 "a git older than 2.36 or a git log that fails, a graft file, a path of a tree that cannot be read or that gitleaks dir passes over unread, an allowlist that cannot be read "
                 "or is malformed, or a key entry whose file no longer matches its fingerprint or sha256; 2 a wrong call (no mode or two, a revision or a "
                 "directory that does not exist). It only reads: a member may run it; a member's guard refuses a write in CONF/secret-scan, so a member cannot allow its own finding."),
        "scripts": ["secret_scan.py"],
        "usage": [],
        "opts": [opt("--project", "the project whose allowlist is read (default: the stored project of the repository; none: an empty allowlist)", "PROJECT", "project"),
                 opt("--range", "scan the commits of A..B, both resolved to commit ids first", "A..B"),
                 opt("--commit", "scan one commit", "REV"),
                 opt("--tree", "scan the files of a directory instead of commits", "DIR", "dir"),
                 opt("--allow", "the allowlist file, instead of CONF/secret-scan/PROJECT.allow (it must exist)", "FILE", "file"),
                 opt("--json", "print one JSON object (kind qargi-secret-scan): verdict, mode, target, commits, allowlist, allowed, findings, reason and line")],
        "examples": ["qargi secret-scan --range origin/develop..HEAD", "qargi secret-scan --commit HEAD --json",
                     "qargi secret-scan --tree . --allow ~/allow.txt"],
    },
    "team": {
        "summary": "Run a task with a lead and role agents (opt-in)",
        "desc": ("For a change that affects usage: the build member changes the code, the write member updates the operational docs, the "
                 "review member judges both. The lead is the session you work in, a cloud lead, or a session started in the console; all follow "
                 "the lead contract. Each member returns its own series against its own base."),
        "scripts": ["team.sh"],
        "verbs": {
            "brief": verb("Print the brief a lead needs for one task", [("PROJECT", "project:teams"), ("TEAM", "team")],
                          [opt("--task", "what to do", "TEXT"), opt("--done", "an executable check for the builder's part", "COMMAND"),
                           opt("--base", "the builder's base branch (needed when the project says @dispatcher)", "BRANCH", "branch"),
                           opt("--write-done", "the writer's check", "COMMAND"), opt("--review-done", "the reviewer's check", "COMMAND")]),
            "check": verb("Check a collected team run: every member and the lead's report", [("RUN_DIR", "dir")]),
            "contract": verb("Print the lead's contract", desc="The procedure every lead follows, whoever it is."),
        },
    },
    "memory": {
        "summary": "Check a memory store, list its tiers, read a note, split, merge or copy stores",
        "desc": ("split, merge and copy work between two stores, each a directory of notes, a .jsonl dump (read-only: a source, never a "
                 "target) or a memstore_ id. A note with a name starting with a dot, or that a store cannot hold, makes the plan refuse and name it. Nothing is "
                 "deleted: what a split moves out of a store goes to /_archive/<date>/ and a collision to /_conflicts/<date>/, and the "
                 "origin of every note written is added to its Sources: line, so each change can be undone. Without --approved they "
                 "print the plan and its token and change nothing; a store whose notes changed since the plan is refused. "
                 "The two stores of a cloud project and how an agent reads them: qargi help memory-stores."),
        "scripts": ["memory.sh", "tierwrite.sh", "tierplan.py", "tiers.py"],
        "verbs": {
            "lint": verb("Check a store against the canon", [("STORE_ID", "store")], [opt("--kind", "recipes or reference (for a store before the canon)", "KIND", ("recipes", "reference"))]),
            "get": verb("Print one note", [("STORE_ID", "store"), ("PATH", "none")], examples=["qargi memory get memstore_01ABC /shared/INDEX.md"]),
            "tiers": verb("List the project's memory tiers (repo, cloud, project, shared, system): where each is, whether it exists, its notes", [],
                          [PROJECT_OPT, opt("--json", "machine-readable")],
                          desc=("A tier is one memory store of the standard layout at a fixed rank, highest first: repo > cloud > project > shared > system. "
                                "Where they are comes from the project's answers (memory.tiers; each key is optional and has a default). "
                                "The reference store is not a tier. Reads only; nothing is created or changed.")),
            "check": verb("Check every existing memory tier against the canon, and that no note lives in two tiers", [], [PROJECT_OPT],
                          desc=("Runs the canon check on each tier that exists, then reports a note path present in two or more tiers (structural files such as "
                                "README.md and INDEX.md repeat per tier and are fine). A tier that does not exist (memory init creates it) or cannot be reached is information, not a failure. "
                                "Exit 1 when anything failed.")),
            "init": verb("Create a memory tier (repo, project, shared or system) as an empty store of the standard layout", [("TIER", "none")],
                         [PROJECT_OPT, WORKTREE, PLAN, APPROVED],
                         desc=("Without --approved it shows what would be created and a plan token and changes nothing. It refuses a tier that holds files that are not "
                               "a standard store, one whose place overlaps another tier, a repo tier outside the checkout, and the cloud tier (provision creates that). "
                               "The repo tier is written inside your repository checkout: qargi never commits it, so review it and commit or ignore it yourself; the plan names the branch checked out "
                               "there, which is where the files must be committed. --worktree DIR writes the repo tier into another worktree of the repository instead (the same path inside it), "
                               "and the plan then names the branch of that worktree; it is refused for any other tier. "
                               "A tier that is already set up says so and exits 0.")),
            "move": verb("Move notes from one tier to another, with the original archived in the first", [("PATH", "none")],
                         [PROJECT_OPT, opt("--from", "the tier the notes are in", "TIER", ("repo", "cloud", "project", "shared", "system")),
                          opt("--to", "the tier they go to", "TIER", ("repo", "cloud", "project", "shared", "system")), WORKTREE, PLAN, APPROVED],
                         desc=("PATH is one note (ending in .md) or a folder prefix under shared/ or roles/ROLE/. Only notes move, never indexes. A note must live in one tier, "
                               "so it refuses a path that is also in another tier. Nothing is deleted: the original goes to /_archive/<date>/ of the first tier and each copy "
                               "records its origin. Without --approved it prints the plan and its token and changes nothing; a tier whose notes changed since the plan is refused. "
                               "A move that has the repo tier at one end warns where its files must be committed, and --worktree DIR (refused when neither end is the repo tier) uses the repo tier "
                               "of that worktree of the repository instead of the checkout's.")),
            "split": verb("Copy the notes a selector picks into another store, optionally archiving the originals", [("FROM", "file"), ("TO", "file")],
                          [PREFIX, ROLE_SEL, NOTE_KIND, opt("--archive", "move the originals to /_archive/<date>/ in FROM (with their origin in Sources:)"), PLAN, APPROVED],
                          desc="At least one of --prefix, --role and --note-kind is needed; a note must match every one given. Notes already in TO are left; a different one goes to /_conflicts/<date>/ in TO.",
                          examples=["qargi memory split ./memory ./build --role build --archive", "qargi memory split ./memory ./build --role build --archive --plan TOKEN --approved \"go\""]),
            "merge": verb("Add every note of FROM that TO lacks", [("FROM", "file"), ("TO", "file")],
                          [POLICY, PLAN, APPROVED],
                          desc="FROM is only read. A note whose original sits in TO's archive is moved back from it, so merging what a split wrote undoes the split.",
                          examples=["qargi memory merge ./build ./memory"]),
            "copy": verb("Copy notes into another store, leaving the source as it is", [("FROM", "file"), ("TO", "file")],
                         [PREFIX, ROLE_SEL, NOTE_KIND, POLICY, PLAN, APPROVED],
                         desc="Without a selector every note is copied except /CANON.md. Each copy records its origin in Sources:."),
        },
    },
    "canon": {
        "summary": "Bring a project's two memory stores to the standard layout and keep them there",
        "desc": ("The canon fixes the layout and the note format of both stores (shared/ and roles/<role>/, a header on every note, an "
                 "index with a Load column). plan and apply set up an empty store and keep a current one current; a store of an older layout or canon version is reported as unknown and not changed. "
                 "A store that cannot be listed (the cloud tool missing, not logged in, no access) is reported as `unreachable: <reason>`, exits 1 and is never taken for an empty one: no plan is advised or made for it, and apply, seed-role and promote write nothing. A project with no store recorded checks clean."),
        "scripts": ["canon.sh"],
        "verbs": {
            "check": verb("Report conformance and the version of each store", [("PROJECT", "project")], [KIND]),
            "plan": verb("Print every step needed to reach the current canon (changes nothing)", [("PROJECT", "project")],
                         [KIND]),
            "apply": verb("Run the plan", [("PROJECT", "project")], [KIND, PLAN, APPROVED]),
            "seed-role": verb("Write a role's baseline notes without overwriting anything", [("PROJECT", "project")],
                              [opt("--role", "the role, or shared", "ROLE", ROLES + ("shared",)), APPROVED]),
            "promote": verb("Move a role's note to shared/", [("PROJECT", "project")],
                            [KIND, opt("--path", "the note, /roles/<role>/...", "PATH"), APPROVED]),
            "audit": verb("Report a session that wrote under another role's folder", [("PROJECT", "project")], [KIND]),
        },
    },
    "credential": {
        "summary": "Check or set up the tokens qargi uses",
        "desc": "Tokens live in files only you can read, outside every repository, and never in a command line, the tracker or the audit log.",
        "scripts": ["cred.sh"],
        "verbs": {
            "check": verb("Probe the repository token: it must read and should not push", [("PROJECT", "project")],
                          [opt("--allow-write-token", "accept a token that can push, knowingly")]),
            "setup": verb("Set up the cloud lead's write token (prefer: qargi lead grant)", [("KIND", ("lead-push",)), ("PROJECT", "project")],
                          [opt("--from-file", "read the token from a file instead of stdin", "FILE", "file"),
                           opt("--allow-more-repos", "accept a token that can also write to other repositories"), ASKED, PLAN, APPROVED],
                          desc=("Checks the token itself against GitHub (fine-grained, this repository only, no Administration), stores it mode 600, "
                                "creates a vault with a bearer credential, attaches it to the lead's deployment and records the grant. The grant (lead.push.cloud branches, "
                                "with the defaults it fills in) widens the push answers (qargi help project set): after its own line the plan shows all eight as the grant "
                                "leaves them, and its token covers them; the apply plans them again before the token is checked, so a push answer changed since the plan is "
                                "plan-stale with no token file written and no vault asked, and the grant is recorded through the gate of qargi project set with the words "
                                "of --approved, the owner's own (audit line project:push-grant). A rotation widens nothing and passes plain. If the answers change while "
                                "the token is being stored, the grant is not recorded, and the message names the token file and the vault that were kept. A member run "
                                "is refused (member-lead-verb, exit 2) before the token is read or a host is asked.")),
        },
    },
    "discover": {
        "summary": "Find, recommend and install tools for the roles of a project",
        "desc": ("A tool is a skill, an MCP server, a package for the sandbox or a built-in tool of the agent. search looks in the reviewed "
                 "catalog and your library and, with --online, in the registries and skills indexes that catalog/sources.json lists (sources lists them). recommend ranks the catalog for "
                 "each role of a project by the stack it sees in the repository, leaving out what the role has. install asks which scope the tool "
                 "should reach (user, user-role, project, project-role), then goes through the existing gates: a skill is "
                 "imported with its review and your approval of exactly that content, linked at the scope, and offered to the cloud agents it "
                 "reaches with the plan shown first; an MCP server gets a draft tool record (no vault_ids, no write_ok, every policy always_ask) "
                 "and the qargi tool import command that takes it in. Nothing found online is installed on trust. A verb reaches an outside host only when it is given "
                 "--online; research keeps what it saw of one online entry as a report of signals, flags and quote indices (never the text a source wrote). install changes skills and "
                 "research and any verb given --online reach outside hosts, so a local member's run refuses them (member-lead-verb, exit 2) before anything is read or requested, and its guard refuses them too. "
                 "search, show, recommend and research take --json and print one document of their own (qargi-discover-search, qargi-discover-entry, qargi-discover-recommend, "
                 "qargi-research-report)."),
        "scripts": ["discover.py", "research.py"],     # research.py parses the options of discover research (--online, --refresh, --dry-run, --json, --quotes)
        "verbs": {
            "sources": verb("List what is searched: the catalog, the library and each source of catalog/sources.json with its hosts", []),
            "search": verb("Search the catalog, your library and, with --online, the registries", [("QUERY", "none")],
                           [opt("--kind", "only this kind: skill, mcp, package or agent-tool", "KIND", ("skill", "mcp", "package", "agent-tool")),
                            opt("--role", "only tools recommended for this role", "ROLE", ROLES),
                            opt("--online", "also search the registries and skills indexes of catalog/sources.json (audited; only the words of the query that are terms are sent)"),
                            opt("--dry-run", "with --online: print the requests the search would make (only the words of the query that are terms: "
                                "lower-case letters, digits and hyphens) and fetch nothing"),
                            opt("--json", "print the entries found as one document of kind qargi-discover-search instead of their text; not together with --dry-run")],
                           examples=["qargi discover search pdf", "qargi discover search github --online --kind mcp"]),
            "recommend": verb("Rank the catalog for the roles of a project", [("PROJECT", "project", True)],
                              [opt("--role", "only this role", "ROLE", ROLES),
                               opt("--json", "print the ranking as one document of kind qargi-discover-recommend instead of its text")],
                              examples=["qargi discover recommend acme --role build"]),
            "show": verb("Show one entry: what it is, its risk and how it installs", [("ID", "entry")],
                         [opt("--online", "ask an online ID's source for its entry (without it the local cache answers, else research-online-needed)"),
                          opt("--dry-run", "with --online: print the request it would make and fetch nothing"),
                          opt("--json", "print the entry as one document of kind qargi-discover-entry instead of its text; not together with --dry-run")],
                         desc=("An online ID (SOURCE:NAME of a source of catalog/sources.json) is shown without the text its source wrote: "
                               "its name, version, risk and how it installs, and when it was fetched.")),
            "install": verb("Install an entry: review, approval, scope, link", [("ID", "entry")],
                            [opt("--scope", "user, user-role, project or project-role (default: ask)", "SCOPE", ("user", "user-role", "project", "project-role")),
                             opt("--project", "the project, for the project scopes", "PROJECT", "project"),
                             opt("--role", "the role, for the role scopes", "ROLE", ROLES),
                             opt("--dry-run", "print the plan and stop; changes nothing (an online ID from the local cache; with --online, the request "
                                 "it would make, and nothing is fetched)"),
                             opt("--online", "ask an online ID's source for its entry; an install of an online ID, or of a skill whose source is a "
                                 "repository URL (its import fetches it), needs it (research-online-needed)"),
                             opt("--research", "the stored research report that goes with the import (its full digest), or none. It must be of this entry: "
                                 "of an online entry its source, its name and, when both give one, its version; of a catalog entry the pack its entry names "
                                 "and, when both give one, a skill's repository or the server (scheme, host, port) of an MCP server's endpoint, and a report "
                                 "that names an entry is refused for a catalog MCP server. A report of another entry is refused (research-entry-mismatch) before "
                                 "anything is planned or written", "DIGEST"),
                             opt("--capability", "the capability this serves (an id of qargi capability list, as capability decide --action install "
                                 "prints it): a skill's import writes it into its audit line and the pack's record, where qargi capability close finds the pack, and an MCP "
                                 "server's draft prints it in the tool import command; refused (exit 2) for a package or an agent tool. Without --research it selects the "
                                 "research report the capability records (capability interpret --candidate ID), held to the entry and given to the import as --research", "CAP"),
                             opt("--compatible", "the providers the pack works with (default: the catalog entry's, else asked)", "LIST")],
                            desc="Interactive: it asks at the terminal, and your answers are the recorded approvals.",
                            examples=["qargi discover install skill-pdf --project acme --role write"]),
            "research": verb("Research one online entry: signals and flags of its public pages, kept as a report", [("ID", "entry")],
                             [opt("--online", "fetch the pages (without it the newest stored report of the entry is printed, else research-online-needed)"),
                              opt("--refresh", "with --online: fetch again what the cache holds"),
                              opt("--dry-run", "with --online: print the requests it would make and fetch nothing"),
                              opt("--quotes", "write the text the sources wrote (bounded quotes) to a private file for the owner to read, and print only its path"),
                              opt("--json", "print the report as one document of kind qargi-research-report (signals, flags, classes and quote indices, never the text a source wrote) instead of its text; not together with --quotes")],
                             desc=("ID is SOURCE:NAME of a registry or a skills index of catalog/sources.json. Every request goes through the one fetcher "
                                   "(the source's hosts at every hop, public addresses, a budget of 25 requests, 8 MB and 90 seconds, the fetch log), and "
                                   "the report (STATE/research/reports/, named by its digest) holds typed values: the printed report shows "
                                   "signals, flags, text classes and quote indices, never the text a source wrote. A member run is refused."),
                             examples=["qargi discover research mcp-registry:io.example/files --online"]),
        },
    },
    "capability": {
        "summary": "A need of a project's agents: candidates, decision and closure",
        "desc": ("A capability is what the agents of a project must be able to do that a plain checkout does not give them. It is recorded once, with the roles that "
                 "need it and the targets derived from the project (each role on each runtime and surface the project uses), then interpreted into candidates, "
                 "decided and closed. The record is STATE/capabilities/PROJECT.jsonl, a working record, not exported; the verbs change only that record and the audit log: "
                 "nothing is installed, linked or imported by them. need, interpret, decide, brief, close, supersede and any verb given --online are the lead's: a member run "
                 "refuses them (member-lead-verb, exit 2) before anything is read or requested; list and show only read. Every verb takes --json and prints one "
                 "document of its own instead of its text: list and show the record (qargi-capability-list, qargi-capability), need, interpret, decide, close and supersede what "
                 "the call did with the capability after it (qargi-capability-transition), brief its task (qargi-capability-brief); a refusal prints none."),
        "scripts": ["capability.py"],
        "verbs": {
            "need": verb("Record a need", [("TEXT", "none", True)],
                         [PROJECT_OPT,
                          opt("--role", "a role that needs it, repeated or comma separated (default: every work role of the project)", "ROLE", ROLES),
                          opt("--kind", "the kind of answer asked for", "KIND", ("skill", "mcp", "package", "agent-tool")),
                          opt("--terms", "the search terms, at most six words of letters, digits and hyphens: the only words a later research sends out", "WORDS"),
                          opt("--source", "who states it (default owner; noticed with --from-noticed)", "SOURCE", ("init", "lead", "noticed", "owner")),
                          opt("--evidence", "what supports it, in words (repeatable)", "TEXT"),
                          opt("--from-noticed", "make the capability from this noticed note (qargi noticed list): its id decides the capability's id, so a second call, or one after a call that "
                              "stopped half way, ends with one capability and the note resolved followup. The note is evidence only: the need is TEXT, given then "
                              "or by the same call with TEXT later, and capability brief refuses until there is one", "NOTE"),
                          opt("--json", "print what the call did as one document of kind qargi-capability-transition (with the capability after the call) instead of its text")],
                         desc=("The need is stored cleaned: whitespace folded, at most 300 characters, secret-looking strings redacted. Terms are only what --terms gives: they are never "
                               "taken from the need. Targets are derived from models.provider (local and cloud) and the extra local runtimes; a project that names no runtime is refused. "
                               "Writes an audit line, capability-need; a need in words names its transition id there, and its record marks that line pending until it is written. "
                               "The same call again (the same words, roles, kind, terms, source and evidence) after one that stopped before the line was marked written finishes "
                               "that capability, writing the line once (with --json: changed false, audit_completed true); a need whose line is marked written is never "
                               "taken for it, so the same call later records a new need."),
                         examples=["qargi capability need \"render the man page\" --role write --terms \"man roff\"",
                                   "qargi capability need \"render the man page\" --from-noticed 1a2b3c4d5e --role write"]),
            "list": verb("List the capabilities of a project", [], [PROJECT_OPT, opt("--json", "print the list as a document of kind qargi-capability-list")]),
            "show": verb("Show one capability: need, targets, candidates, decision and closure", [("CAP", "none")],
                         [PROJECT_OPT, opt("--json", "print the capability as a document of kind qargi-capability")]),
            "interpret": verb("List the candidates for a need: library, catalog, registry, external, author", [("CAP", "none")],
                              [PROJECT_OPT,
                               opt("--terms", "replace the terms of the need with these (the only words sent with --online)", "WORDS"),
                               opt("--online", "also ask the registries and skills indexes of catalog/sources.json for the terms (audited; without terms nothing is asked); "
                                   "the --candidate lookups and that search share one budget of 25 requests, 8 MB and 90 seconds"),
                               opt("--candidate", "name a candidate: an ID of qargi discover search, an https URL, or a directory (a path that starts with /, ./, ../ or ~); repeatable. "
                                   "An online ID is answered from the local cache, else research-online-needed. When one online ID is named, the newest stored research report of it "
                                   "(made by discover research) is recorded on the capability, nothing more being fetched; an interpretation that names none, or more than one, records none", "ID_OR_URL_OR_DIR"),
                               opt("--json", "print what the call did as one document of kind qargi-capability-transition (with the capability after the call) instead of its text")],
                              desc=("Decides nothing, and the capability stays open. The classes come in this fixed order: library (packs the library holds), catalog (catalog/tools.json), "
                                    "registry (only with --online), external (what you named) and author (always last). Library and catalog entries are matched here against the terms, or when there are none against the "
                                    "words of the need; nothing of the need, the project or a role is ever sent. Each candidate shows eligible, for each runtime of the targets evaluated for that "
                                    "runtime and surface alone (an entry that declares no providers yet counts as eligible: its declaration is given at import), have for each role, and risk."),
                              examples=["qargi capability interpret cap-1a2b3c4d --terms \"man roff\"", "qargi capability interpret cap-1a2b3c4d --online --terms man"]),
            "decide": verb("Record the decision on one candidate", [("CAP", "none")],
                           [PROJECT_OPT,
                            opt("--candidate", "the candidate's id, one of those interpret listed (none with decline)", "ID"),
                            opt("--action", "link a library pack; install a catalog or registry skill or MCP server; import a registry or external one; author; package or agent-tool for a catalog entry of that kind; decline",
                                "ACTION", ("link", "install", "import", "author", "package", "agent-tool", "decline")),
                            opt("--why", "the reason, in words", "TEXT"),
                            opt("--json", "print what the call did as one document of kind qargi-capability-transition (with the capability after the call) instead of its text")],
                           desc=("Changes only the record: nothing is installed, linked or imported. An action that does not fit the candidate's class, or package and agent-tool for a candidate that is not a catalog "
                                 "entry of that kind, is refused (capability-action). A capability is decided once (capability-state afterwards, also for a call that "
                                 "read it open while another decided it); decline closes it. Writes an audit line, capability-decide, naming the decision's transition id: "
                                 "a call stopped before that line is finished by the same decide again, which writes it once.")),
            "brief": verb("Print the task that has a member draft the pack of an author decision", [("CAP", "none")],
                          [PROJECT_OPT,
                           opt("--name", "the pack to draft: lower-case letters and digits in words joined by hyphens, at most 40 characters", "NAME"),
                           opt("--kind", "skill or tool", "KIND", ("skill", "tool")),
                           opt("--scripts", "the skill will carry scripts: the role is build, not write"),
                           opt("--json", "print the brief as one document of kind qargi-capability-brief instead of its text")],
                          desc=("Dispatches nothing. The brief names the role, the need in the lead's own words, the scope (everything under .qargi-drafts/skills/NAME, or the tool's two files under .qargi-drafts/tools/) and the "
                                "DONE check, qargi skill lint or qargi tool lint --draft, which qargi makes from the validated name; no research and no candidate text is in it. Only after a decision to author "
                                "(capability-action otherwise).")),
            "close": verb("Check that the pack serves every target and close the capability", [("CAP", "none")], [PROJECT_OPT, opt("--json", "print what the call did as one document of kind qargi-capability-transition (with the capability after the call) instead of its text")],
                          desc=("For each target (role, runtime, surface): linked (a link reaches the role and it has not disabled the pack; the packages in its apt list; the tool on the tools line of every registered member of the role, "
                                "a member whose definition file is not there counting as one without it), "
                                "eligible (the pack's providers include the runtime, its approval is present and matches its content) and delivered. The packs looked at are the one of the decided candidate and those "
                                "imported or updated with --capability CAP, found by the audit line of that import or update or by the pack's record, which keeps the capability ids (so a rotated audit log loses no pack). "
                                "delivered is yes when the render manifest of the runtime for the project, or for a skill the newest member-skill snapshot of a run prepared for the role on that runtime "
                                "(packs.member_skills), or on the cloud surface the last apply record of the instance PROJECT-ROLE (qargi packs apply INSTANCE) while the instance registered now under that name is the deployment, agent and version it names, names the pack at the approved hash, no when such a record "
                                "names another hash or does not name it, and unknown where qargi keeps no such record (a runtime never rendered, an instance never applied, or removed or registered again since its apply); it is printed and does not gate. A target that is not linked, or not "
                                "eligible, is refused with capability-not-met naming the runtime and the capability stays decided; otherwise it is satisfied. Writes an audit line, capability-close, naming the closure's "
                                "transition id: a close stopped before that line is finished by the next close, which writes it once.")),
            "supersede": verb("Record that another capability takes the place of this one", [("CAP", "none")],
                              [PROJECT_OPT,
                               opt("--by", "the capability of the same project that takes its place (an id of qargi capability list; not superseded itself)", "CAP2"),
                               opt("--why", "the reason, in words", "TEXT"),
                               opt("--json", "print what the call did as one document of kind qargi-capability-transition (with the capability after the call) instead of its text")],
                              desc=("Changes only the record: nothing is installed, linked or removed. An open or decided capability becomes superseded, once, naming the "
                                    "one that takes its place; a satisfied, declined or superseded one is history (capability-state), as is superseding it by a capability "
                                    "that is superseded itself, and a capability that is not there is capability-unknown. Writes an audit line, capability-supersede, naming "
                                    "the transition id: a call stopped before that line is finished by the same supersede again, which writes it once. The lead's: a member "
                                    "run refuses it (member-lead-verb, exit 2), and its guard refuses it too."),
                              examples=["qargi capability supersede cap-1a2b3c4d --by cap-5e6f7a8b --why \"the second need covers it\""]),
        },
    },
    "export": {
        "summary": "Save a project's setup, definitions and memories to one file",
        "desc": ("Writes one archive of the parts you select: config (project answers, the owner's rules for the person and the projects, instances, profiles, the skill and tool library), "
                 "definitions (the cloud agents, deployments and environment as they are now, secrets removed), memories (every note of the "
                 "memory and reference stores), state (session tracker, audit log) and credentials (token files; only in an encrypted "
                 "archive). It asks what to include and for an optional password; with one, the whole archive is encrypted by gpg (AES-256) and "
                 "the password never goes into a command line. It only reads, with one exception: the skill and tool library is read under its lock, and like every "
                 "verb that takes that lock the export first completes or rolls back the transaction a stopped verb left, so the archive holds one published "
                 "generation of each pack and never the library's lock, its .txn/ journal or a record's temporary file. The library's medium and generator "
                 "packs are left out, with a note: a medium or a generator enters a library only through qargi packs seed."),
        "scripts": ["transfer.py"],
        "usage": [],
        "opts": [opt("--project", "only these projects, comma separated (default: ask, or all)", "NAMES", "project"),
                 opt("--only", "the parts: config, definitions, memories, state, credentials (default: ask)", "PARTS", ("config", "definitions", "memories", "state", "credentials")),
                 opt("--out", "the file to write (default: qargi-export-<time>.tar.gz[.gpg] here)", "FILE", "file"),
                 opt("--password-file", "encrypt with the first line of this file", "FILE", "file"),
                 opt("--no-encrypt", "write the archive without a password (for scripts)")],
        "examples": ["qargi export", "qargi export --project acme --only config,memories --no-encrypt --out acme.tar.gz"],
    },
    "import": {
        "summary": "Restore from an export, choosing what and how",
        "desc": ("Reads an archive made by qargi export (asking for the password when it is encrypted), shows what is inside, asks which "
                 "parts and projects to import and, for each part, how to treat what already exists: merge (add what is missing), overwrite "
                 "(also replace what differs) or replace (make it match the archive, removing the rest). It then prints the plan and writes "
                 "nothing until you confirm; replaced and removed items are saved under the state directory first. The archive is treated as "
                 "untrusted data: names and checksums are verified. Definitions are restored as files only (rebuild with provision). The origin of a pack record it brings is kept as written "
                 "and marked restored: qargi skill|tool update and packs outdated --online contact it only once --set-origin confirms one. A skill or tool record never brings "
                 "its approval (its sha256): import takes it out, unless the stored record of the same pack carries the same one, and a note says how many records carried one; "
                 "until the owner approves the pack on this machine with qargi skill|tool seal NAME (a plan token and the owner's words), check reports it "
                 "(library-unapproved), link and update refuse it, and provisioning, packs apply and packs load deliver nothing from it. A skill or tool record "
                 "that is not one JSON object refuses the archive, nothing written. A provider pack (packs/providers/NAME) comes in unsealed the same way (sealed false, "
                 "its content hash, approval words and executable hashes taken out, unless the stored record of the pack is sealed with the same hash, whose seal is kept): "
                 "no project uses it, its executables are not run and no verification counts for it until qargi provider seal NAME; verification records never travel "
                 "(the state part holds the session tracker and the audit log only). A pack name is unique across skills, tools, media and generators: an archive "
                 "that would add a skill or tool under a name a pack of another kind holds here, or that holds one name under two kinds, is refused in every mode, "
                 "the dry run too, naming each clash (exit 1, nothing imported), and the check runs again under the library's lock before anything is written. "
                 "The owner's acceptances of skills qargi does not manage (packs/accepted.json, qargi skill accept) come in only where this machine holds the same "
                 "one already (the same scope, name, resource, runtime and content hash; this machine's record is written): every other acceptance is left out, "
                 "a note counts them, and those skills are not accepted here until qargi skill accept PROJECT NAME (a plan token and the owner's words); an "
                 "accepted.json that is not one JSON object with a user and a projects object refuses the archive, nothing written. The pack library is "
                 "written under its lock, and its transaction (the lock, the intents and staged records of .txn/, a record's temporary file) is never restored: a note "
                 "names what is left out. Nor is a medium or generator pack (packs/media/, packs/generators/) restored, changed or removed, "
                 "whatever its record approves: a note names what is left out, and qargi packs seed brings in the ones qargi ships. Memory "
                 "notes go to the stores named in the project's answers. The owner's rules (qargi prefs) come in key by key: what asks more or is about style is taken (merge keeps a choice stored here), what "
                 "can ask less, and every note, is left out with the command for the owner's terminal, and no mode removes a rule stored here. "
                 "The answers come from the terminal, or from the file QARGI_TTY_IN names when that is set: so a confirmation does not show that a person typed it, and a lead asks the owner before it runs this. "
                 "The plan names each change of runs.owned_refs with the old and the new list; an import approves none and removes the approved copy of a project whose answer, id or repo.path it changes "
                 "(it stores nothing when it cannot), so a plain local clean of a finished run uses "
                 "a changed one only after qargi project set (see local clean). An archive's project answers never add or change models.extensions, "
                 "models.extra_runtimes, models.run_options, models.accept_no_barrier, models.accept_no_sandbox or models.reads_ack (they take a plan token and an approval: qargi provider enable, disable, accept, including qargi provider accept NAME --surface local --no-sandbox), nor "
                 "packs.member_skills (only qargi packs member-skills stores it, with a plan token and an approval; an archive may hold it off), nor the lead's answers ci.not_gates, "
                 "methodology_accepted, review.reject_trailers, backlog.archive and backlog.section (a member's project set is refused them too), nor render (render.owner, the key "
                 "that signs the envelopes that authorize spend, and render.broker, the program the lead's render gate runs: project set takes a plan token and the owner's words for them); "
                 "an archive may keep or drop entries of such a list but not add or change one: the stored value stays, "
                 "or the key is left out, and a note says so. Import also preserves models.runtime_exec in full, even when absent from the archive. Only qargi provider accept --executable or --clear changes these pins. The owner answers (every key under owner and grants, and release.tag_sign) are held to the stored value in both directions: "
                 "an archive may neither add nor change nor drop one (dropping release.tag_sign or grants.epoch weakens the project as adding one does), so they keep the stored value "
                 "whatever the archive holds, also where it lacks the key, and none is added; only qargi project set and unset change them (a plan token and the owner's words, "
                 "as docs/flow/owner-keys.md says), and a note says so. The push answers (lead.push and every key below it, branches.push_features, branches.push_develop and branches.develop_deploys: "
                 "what is pushed to origin without the owner being asked each time) are held the same way: they keep the stored value whatever the archive holds, also where "
                 "it lacks the key, and none is added, so a new machine gets no push grant from an archive; only qargi project set and unset change them (a widening with "
                 "a plan token and the owner's words), and a note says so. The answer push_request (docs/flow/push-requests.md) is held the same way: another machine has its own "
                 "mailbox, so set it there with qargi project set. The checks of a project that is stored here (test_command, gates, release.test_command and task_check.sandbox) are held the same way, "
                 "whatever the archive holds; a project that is not stored here takes the archive's. While the stored attribution rule is on (review.trailer_policy reject), an archive does not weaken it: "
                 "review.trailer_policy and review.reject_trailers keep the stored value, also where the archive lacks them, and repo.long_lived and upstream keep it when "
                 "the archive's would name a branch whose commits a finish reads now; a note says so. The project's id (the answer id, made by qargi project id NAME) is kept: an archive's answers with another id than the stored one are refused in every mode "
                 "(project-id-change, exit 1, nothing imported), a file without one takes the stored id, and where no id is stored the archive's id is kept unless another stored project holds it (project-id-taken, exit 1). "
                 "The last check of the ids and the writes run under one lock of the machine's imports, so two imports at once cannot store one id under two names. "
                 "The answers an archive may not add or change are decided again under the lock of each project's answers, just before the write, against the answers stored then: when the result "
                 "differs from the plan's (qargi packs member-skills or provider enable, disable or accept ran meanwhile), the import is refused "
                 "(exit 1, nothing imported), naming the project and the keys; run it again to see the new plan. "
                 "It asks at a terminal; --dry-run shows the plan without one."),
        "scripts": ["transfer.py"],
        "usage": [("FILE", "file")],
        "opts": [opt("--only", "the parts to import (default: ask)", "PARTS", ("config", "definitions", "memories", "state", "credentials")),
                 opt("--project", "only these projects of the archive, comma separated", "NAMES", "project"),
                 opt("--mode", "merge, overwrite or replace for every part (default: ask for each)", "MODE", ("merge", "overwrite", "replace")),
                 opt("--password-file", "the password is the first line of this file", "FILE", "file"),
                 opt("--dry-run", "print the plan and stop; changes nothing")],
        "examples": ["qargi import acme.tar.gz.gpg", "qargi import acme.tar.gz --dry-run --only memories"],
    },
    "lead": {
        "summary": "The lead session: its context, and the cloud lead's right to push",
        "desc": ("usage and compact-check keep the lead's own context small: usage says how much of it is in use, compact-check says whether a "
                 "compact of the session is safe now and what to re-read after it. Only the lead ever pushes, never a member. With a grant it is told to create agent/* "
                 "branches and open pull requests (an instruction: only branch protection on origin enforces the pattern); every merge is asked of you, and it cannot publish releases. grant and revoke are interactive: "
                 "each step prints its plan and asks you at the terminal, and your answer is the recorded approval. Where the session cannot answer a prompt, the person runs them at their own terminal (qargi provider notes commands says how the lead's runtime does it)."),
        "scripts": ["lead.sh", "lead_usage.py", "lead_state.py"],
        "verbs": {
            "usage": verb("How much of this session's context is in use: tokens of the last turn, percent of a known window, transcript size", [],
                          [PROJECT_OPT, opt("--session", "read the transcript of this session id, looked for among the transcripts of the current directory, the top of its work tree and the repository, in that order (default: the session QARGI_LEAD names; only when QARGI_LEAD is unset or empty, the newest transcript of the first of those that has one; a set id with none gives context: unknown)", "ID"),
                           opt("--transcript", "read this transcript file", "FILE", "file"), opt("--json", "machine-readable")],
                          desc=("The runtime of the project says where its session transcripts are and how to read them (resources.transcripts of its definition): "
                                "the context in use is the input, cache-read and cache-creation tokens of the last assistant turn. The window is the project answer "
                                "lead.context_window (tokens), else the one the runtime's definition gives for the model id of that turn (resources.transcripts.windows), else the "
                                "definition's single window, which is only a guess. The table in the runtime's definition lists the model families, per the vendor's "
                                "models overview of 2026-11-17 and, for 5.6, its model configuration page of 2026-12-22: 1,000,000 tokens for Fable and Mythos 5, 5.1 and 5.2, Opus 4.6, 4.7, 4.8, 5, 5.5 and 5.6, Sonnet 4.6, 5, 5.5 and 5.6, "
                                "Haiku 5.5 and ids that end in [1m] or -1m; 200,000 for Opus 4, 4.1 and 4.5, Sonnet 4 and 4.5 and Haiku 4.5. A dated id takes its family's "
                                "window, and any other id is assumed at 200,000. The table gives the API's window, which the product may cap lower on some plans, so "
                                "lead.context_window overrides it. While the window is only assumed the line shows the tokens in use and says window unknown; set "
                                "lead.context_window, with no percentage and no advice to compact; when the tokens exceed the guess it adds that they do, since the real window is larger. "
                                "A window that the model id gave counts as assumed too once the tokens exceed it (the table is wrong for that id, for example a [1m] id whose entry is smaller than the real window): "
                                "the same line, no percentage and no advice. "
                                "--json says window_source answer, model or assumed; while it is assumed (a model window the tokens exceed included) percent is null (window is the guess) and window_exceeded says whether the tokens "
                                "are beyond it. Read only; a transcript that cannot be found or read prints unknown and exits 0."),
                          examples=["qargi lead usage", "qargi project set acme lead.context_window 1000000"]),
            "compact-check": verb("Is a compact of the session safe now? Exit 0 safe, 1 not, with every reason and the block to re-read after it", [],
                                  [PROJECT_OPT, opt("--advise", "also say whether a compact is advised: from 50% of the window, strongly from 70%; no advice on an assumed window (unknown model window and no lead.context_window), nor when the tokens exceed the window the model id gave"), opt("--json", "machine-readable")],
                                  desc=("Not safe while a local run is prepared and not verified, verified and not applied, or applied and not merged; a merge waits for its "
                                        "resolution; a whole-suite run (feature verify, release verify) is running; the handoff note written by marshal handoff --write is older "
                                        "than the last merge; or a release or hotfix branch is open. An applied run counts as merged by the test local list and local clean use: its applied tip is on a branch other than agent/*, or the commit the tip was rewritten to (ref record --rewrite) is, wherever the run directory lies. It prints the restart block: the handoff note, qargi marshal status, "
                                        "qargi feature status and the open runs, so the lead resumes from stored state. Read only. qargi cannot compact the session itself: the "
                                        "lead (or the person) does, by the runtime's own means. feature finish, the last feature merge of a feature's runs, release finish and marshal handoff print "
                                        "one line when the context is at or above the project answer lead.compact_advice_pct (default 40; 0 turns it off): "
                                        "\"lead: 50%, 100k tokens of context; compact is safe now: compact the session\", or that a compact is not safe yet, with the first reason; while the window is only assumed that line names the "
                                        "tokens and says the window is unknown, with no word of compacting."),
                                  examples=["qargi lead compact-check --advise"]),
            "move-check": verb("Would a move of the lead lose anything now? Exit 0 no, 1 yes, with each thing and how to clear it", [],
                                  [PROJECT_OPT, opt("--json", "machine-readable: project, ok, lost (kind, what, next) and left_out (what, why)")],
                                  desc=("Exit 1 while a move would lose something (kind in --json): a local run that is open or not verified (run: prepared, verified and not applied, "
                                        "applied and not merged), a merge in conflict (merge), a whole-suite run in progress (suite), a release or hotfix whose owner-signed finish is "
                                        "prepared, signed or past an attempted push, an approved cut with steps not done, or an open request for the owner's signature under "
                                        "STATE/sign-requests/ (release; open while the record the verb taking its signature in reads holds it unused and unexpired, and a record that cannot be read is not checked, which is a loss; its next step takes the signature in: qargi release sign-tag VERSION --signature FILE, or qargi release "
                                        "sign VERSION --signature FILE for the release files), uncommitted changes in a work tree of the "
                                        "repository (dirty), a stash (stash), a tag (tag) or another ref (ref) the project's remote does not hold at that commit, a remote-tracking ref "
                                        "the remote has moved or a remote that cannot be asked (remote; the remote is asked with git ls-remote), a directory memory tier or the backlog "
                                        "file outside QARGI_HOME/memory and the repository (memory), and the ledger of qargi gate outside the state directory (ledger). Each line says "
                                        "what to run to clear it. It then lists, whether or not something would be lost, what a bundle does not carry although it is the seat's state (the ref journal, the suite queue, the "
                                        "capability, research and provider verification records, the approved verify.environment declaration, the open signature requests, the fetch stamp of the marshal, the saved "
                                        "copies of runs, the scrub marks, the cloud definitions, the roles, methodologies, profiles, secret-scan allowlists, check-record trust set and "
                                        "instance and agent registries of the configuration): the new seat makes its own, or you copy it by hand. It lists, each by its path, a log of the "
                                        "ledger of qargi gate that no record names (the log of a run still going or killed, or of an aborted or interrupted run): an export leaves it out, "
                                        "so one stray log never takes the ledger around it out of the bundle. Read only."),
                                  examples=["qargi lead move-check", "qargi lead move-check --project acme --json"]),
            "state": verb("Export the lead's state as a bundle a new seat imports, or plan and import one (export DIR is --out)", [("ACTION", ("export", "import")), ("DIR", "dir", True)],
                          [opt("--out", "export: the directory the bundle is written into; new or empty, outside every repository and the qargi directories", "DIR", "dir"),
                           PROJECT_OPT,
                           opt("--repo", "import: the clone of the project to import into (default: the answer repo.path of the project, else the repository around here)", "DIR", "dir"),
                           opt("--plan", "import: the plan token printed by the same import without --plan (the import is planned again under its locks and must give the same token)", "TOKEN"),
                           opt("--approved", "import: the owner's go-ahead for exactly that plan, in the owner's words (written to the audit log)", "WORDS"),
                           opt("--json", "export: print the manifest (the kind qargi-lead-state); import without --plan: the plan object (verb, plan, token, apply, exit); "
                                         "import with --plan: the record of the import, the manifest with its steps marked")],
                          desc=("export --out DIR writes the bundle qargi.lead-state/1 (docs/flow/lead-state.md): manifest.json (the kind qargi-lead-state, written last), the handoff note "
                                "of marshal handoff as handoff.json and handoff.md, config/ (the project's answers, their path answers stated as ${QARGI_HOME}, ${REPO} and ${WORK}, and the pack "
                                "and provider libraries, a pack's executable file marked mode 0700), records/ (the marshal's signers, switch and accepted marks, its local records, the cut, intent "
                                "and receipt records, the history of the whole-suite runs and the ledger of qargi gate, byte for byte; of the ledger no lock, append.lock or dot file, and no log that no "
                                "record names), memory/ (the directory memory tiers below QARGI_HOME/memory, no dot file, and a backlog file there) and repo.bundle (the local branches and pending release refs the project's remote does not hold at the same commit; the remote is asked with git "
                                "ls-remote and the bundle's prerequisites are recorded, or, when it cannot be asked, its remote-tracking refs stand in and the manifest says so). Every path is "
                                "relative to QARGI_HOME, REPO or WORK. A path answer (repo.path, the tier paths, backlog.file, backlog.archive) that names an absolute path outside the three is "
                                "refused (lead-state-unportable); any other answer, a command line for one, is carried as written, with a placeholder only where it names a root (listed in the "
                                "manifest's placeholders, the only strings an import expands). Left out and named: the seat marker marshal.seat, the push grant lead.push, a value whose key names "
                                "a secret, the user information of a URL, a link, a medium or generator, a log of the ledger of qargi gate that no record names (listed by move-check too) and the state a bundle does not carry. Never copied: the instance id, keys and tokens, "
                                "plans, grants, the audit log (its sha256 and length only), the handoff stamp, the env state and the runs. The records are copied as facts and may name paths, the "
                                "host and the user of the seat that made them. Before the bundle is complete its files pass the secret scan (gitleaks, empty allowlist): a finding, or a scan that "
                                "did not run, refuses the export and removes what it wrote (lead-state-secret). Export is read only otherwise and may be repeated; it is not refused while a move would "
                                "lose something, and says so in one line on standard error. "
                                "import DIR is planned: without --plan it writes nothing and prints the plan and its token. The plan names the bundle's digest and source and, per step, what is "
                                "written, merged, already there, kept or withheld: every signer line, the marshal switch and the accepted marks are withheld unless this seat holds the same file "
                                "(each with the owner verb that makes it here), each link to add is named, the approval of a pack record, the seal of a provider pack and an acceptance are "
                                "withheld unless this seat holds the same (the rules of qargi import), a file the bundle would add to a pack this seat holds approved or sealed is left out, "
                                "the origins are marked restored, the owner answers, the gated answers and the push answers branches.push_features and "
                                "branches.push_develop and branches.develop_deploys and the answer push_request keep this seat's values, and so do the answers of an attribution rule that is on here (held: PATH (why): this seat's value stays, the bundle's is not taken), each answer the guard keeps from a member and each path answer it adds or changes is shown with its whole value and every other answer it adds by name, "
                                "the seat marker is never taken, a project id that differs from this seat's or that another project holds is refused (project-id-change, project-id-taken). "
                                "A marshal record is named with its lead and status; one whose lead is this seat's comes in without lead or lease, and one that is no record, a history line "
                                "that is no entry, a note no memory tier of this seat holds and a file outside the layout of the ledger are left out and named. "
                                "Every line of the plan is printed without control or format characters, and a command it gives to paste quotes every value the bundle chose. "
                                "With --plan TOKEN --approved WORDS it takes its lock, the answers' import and project locks and, when the library is written, the library's lock, plans again, refuses a different token "
                                "(plan-stale; plan-missing without --plan), writes the audit line lead-state-import (the bundle's digest, the plan token and the owner's words) "
                                "first, before anything of the bundle enters the repository, removes what a killed import left (its temporary files, each named, and the refs of its fetch namespace), then runs the steps repo, answers, library, marshal, records, release, checks, memory and handoff in order, recording "
                                "each completed step in STATE/lead-state, so an interrupted import continues under a new plan and never redoes a step. Before it writes anything it checks the "
                                "manifest against its kind, the root commit, every file (listed, regular, no link, its length and sha256, a repo.bundle of any size hashed as a stream), every target "
                                "(its class's places, no link on the way; memory only in the tiers this seat's answers name) and every ref. The answers are merged: this seat's values stay, the ones "
                                "it lacks are added, repo.path is the clone imported into (stored answers that name another repository are refused, lead-state-conflict); links.json is merged; any "
                                "other file is written where none is and kept where this seat's differs (named in the record); the history gets the lines this seat lacks, under its lock; "
                                "the ledger of qargi gate comes in whole or not at all, since it is one chain under its HEAD: only when this seat holds no ledger (no GATE_LEDGER elsewhere, "
                                "and no check-record directory, or one that holds no file but locks, which the import removes) and every record verifies against CHECK_RECORD_TRUST or the trust set of "
                                "a base commit this repository held before the bundle was fetched, each log is named by a record, and the chain and HEAD pass the gate's audit; "
                                "otherwise the whole ledger is left out, with one line of the plan that says why (a bundle that carries a log no record names was not made by an export); the "
                                "cut, intent and receipt records are archived below STATE/lead-state/imported/ where no release verb reads them. repo.bundle is verified by git (its prerequisites "
                                "too) and fetched by exact refs with hooks off, no checkout, no filter and no submodule; a ref is created, or moved forward when no work tree has it checked out and "
                                "it stays related to the remote-tracking branch of its name. It ends with what the new session believes, for the check of qargi-session. A member is refused both "
                                "verbs by the guard. Exit 0 done or planned, 1 refused or failed, 2 usage, 70 a defect."),
                          examples=["qargi lead state export --out /tmp/acme-lead --project acme", "qargi lead state import /tmp/acme-lead --repo ~/src/acme",
                                    "qargi lead state import /tmp/acme-lead --plan 0123456789ab --approved \"import it\""]),
            "grant": verb("Guided: create or rotate the grant in three confirmed steps", [("PROJECT", "project:teams")],
                          [opt("--from-file", "read the token from a file instead of asking", "FILE", "file")],
                          desc=("Explains how to create the fine-grained token, checks it, then: token and vault; the GitHub tool; the Push rules. Skips what is in place. "
                                "Each step shows its plan and asks Apply this? [y/N]. The first records the grant, a widening of the push answers: after its yes it asks "
                                "Your words for this grant (they are recorded as the approval): and records the line you type as the approval (an empty line skips the step "
                                "and changes nothing); the other steps record the yes at the terminal. A member run is refused (member-lead-verb, exit 2) before anything is asked."),
                          examples=["qargi lead grant acme"]),
            "status": verb("Show what is in place and what is missing", [("PROJECT", "project:teams")],
                           desc=("It lists who may push: the members; this session (lead.push.local); flow, what feature start, merge and sync and feature finish push "
                                 "by themselves (branches.push_features, branches.push_develop); words, only for push answers wider than the defaults, what the newest "
                                 "project:push-grant line of the audit log says of them: the words it recorded when it stored the grant that is stored now, that the "
                                 "stored grant is not the one it recorded, or that no such line is recorded. That line is a record to read, never an approval: whoever "
                                 "writes the log, or imports an archive, can add one; "
                                "rules, the owner's rules in effect in short (qargi prefs show has them all); no words, the finishes and the pushes of the project and the upgrades of qargi made without the "
                                "owner's words since the last recorded start, resume or compaction of a session of the project, or in the last 7 days when none is recorded (the line says which). It reads "
                                "the last 4 MiB of the audit log and of the ref journal and says when there was more. Then the cloud lead's grant with its token file, vault, agent, GitHub tool, Push "
                                 "rules, deployment and members. Only those cloud lines ask the cloud: a project with no cloud grant needs no login.")),
            "revoke": verb("Take the grant away", [("PROJECT", "project:teams")],
                           desc=("Removes the tool and the Push rules, detaches and archives the credential, deletes the token file. Revoke the token on GitHub yourself. "
                                 "It narrows the push answers, so its project set takes no plan token; a member run is refused (member-lead-verb, exit 2).")),
        },
    },
    "hook": {
        "summary": "Hooks that a runtime's session calls",
        "desc": ("session-start prints the owner's rules first (qargi prefs; at a start, a resume and after a compaction alike), then the lead role's READMEs and indexes of the memory tiers for the project whose repository the "
                 "session is in (a work tree of it counts), the push grant, the open features and the lead card. The whole stays within the limit of the runtime's definition (lead_session.context_cap_chars; --runtime or QARGI_LEAD_RUNTIME names the runtime, else the smallest of those known to run the hook): "
                 "the open features and the tiers get what the rest leaves, and what does not fit is listed. Register it as a SessionStart hook; it prints nothing outside a registered project, but for one strict line in a repository that could be that of a project whose rules ask more and whose own repository is gone. "
                 "Whether the project's runtime has such a hook, and how a session gets its lead identity from it, is in the runtime's notes: qargi provider notes identity."),
        "scripts": ["hook.sh"],
        "verbs": {
            "session-start": verb("Print the SessionStart hook output for the current project",
                                  opts=[opt("--project", "the project, instead of finding it from the directory", "PROJECT", "project"),
                                        opt("--role", "the role to load (default lead)", "ROLE", ROLES),
                                        opt("--runtime", "the runtime that runs the hook, for the limit of the text (default: QARGI_LEAD_RUNTIME; the entry of a runtime's definition names its own)", "NAME")]),
            "subagent-start": verb("Record that a subagent started (SubagentStart hook)", desc=HOOK_REC),
            "subagent-stop": verb("Record that a subagent stopped and how many background tasks it still had (SubagentStop hook)", desc=HOOK_REC),
            "tool-use": verb("Record a successful tool call: its name and a hash of its input (PostToolUse hook)", desc=HOOK_REC),
            "tool-failure": verb("Record a failed tool call: its name, a hash of its input, whether it was an interrupt (PostToolUseFailure hook)", desc=HOOK_REC),
            "notification": verb("Record the type of a notification, for example permission_prompt (Notification hook)", desc=HOOK_REC),
            "stop-failure": verb("Record the error type a turn ended with, for example rate_limit (StopFailure hook)", desc=HOOK_REC),
            "pre-compact": verb("Record that the context is being compacted (PreCompact hook)", desc=HOOK_REC),
        },
    },
    "supervise": {
        "summary": "Find stalled agent runs: notify, prepare a nudge, never act alone",
        "desc": ("Hooks only record (the run-event verbs of qargi hook append ids, times, a tool name and a hash to a per-run file under "
                 "the state directory; no command, message or error text). One idempotent "
                 "tick is the only actor: it folds those files, the local-run registry and the session tracker into runs.json and classifies "
                 "each unfinished run in a fixed order: waiting on an approval (not a stall), stopped by an API error, interim (turn ended, "
                 "background work running, a cap of about 35 minutes), looping (three identical tool digests in a row), suspected dead (no "
                 "activity for too long); for cloud sessions requires_action, budget_reached, stale while running, idle awaiting review. It acts "
                 "only by printing `QARGI SUPERVISE <class> <run> <next-action>` lines, appending to supervisor.log and the audit log "
                 "(origin supervisor), and PREPARING a nudge in nudges.jsonl. A nudge is a fixed template, at most 2 per run with at least "
                 "10 minutes between them, never while the run waits on an approval or has little budget left, and never an approval. A "
                 "script cannot message a local subagent: the coordinating session delivers the prepared nudge and records it with delivered, "
                 "and only then does it count. A cloud nudge is sent only by nudge, which needs --asked. Nothing sends automatically; the "
                 "thresholds are data in lib/supervise-defaults.json, conservative floors until `qargi report` shows real run lengths. "
                 "Run the tick on a timer or a loop; status warns when it has not run for twice its interval."),
        "scripts": ["supervise.sh", "supervise.py"],
        "verbs": {
            "tick": verb("Fold the events, classify the runs, print what needs attention, prepare nudges",
                         opts=[opt("--now", "act as of this time (2026-10-30T12:00:00Z); for tests and replays", "ISO"), opt("--json", "print the result as JSON")],
                         desc="Run twice with nothing new it prints nothing the second time.",
                         examples=["qargi supervise tick"]),
            "status": verb("Show the runs by class and the nudges waiting; warns when the tick is overdue",
                           opts=[opt("--now", "compare the last tick with this time", "ISO"), opt("--json", "print the registry as JSON")]),
            "nudge": verb("Send the fixed nudge to a cloud session, only when the caps allow", [("SID", "session:active")],
                          [ASKED, opt("--now", "act as of this time; for tests and replays", "ISO")],
                          desc=("Refused when the session waits on an approval or has little budget left, when 2 nudges were already counted, or "
                                "within 10 minutes of the last one. The message is the fixed template, never text from the agent."),
                          examples=["qargi supervise nudge sesn_abc --asked \"nudge it, it has been quiet for hours\""]),
            "delivered": verb("Record that you delivered a local run's prepared nudge", [("KEY", "none")],
                              [opt("--now", "record this delivery time; for tests and replays", "ISO")],
                              desc="KEY is the agent id the tick printed. Only then does the nudge count against the cap."),
            "hooks": verb("Print the settings.json hook snippet for the run-event handlers",
                          opts=[opt("--qargi", "the command to put in the snippet (default qargi)", "COMMAND")],
                          desc="It never writes the file: merge the entries into your Claude Code settings.json yourself."),
        },
    },
    "help": {
        "summary": "Show help",
        "desc": "qargi help shows the commands to start with; qargi help all every command, the extras included; qargi help COMMAND the verbs and options of one; qargi help TOPIC explains an idea, and qargi help TOPIC SUBTOPIC one part of it that the topic lists (qargi help guard barriers). Every command also takes --help.",
        "scripts": [],
        "usage": [("all|COMMAND|TOPIC", "help", True)],
        "opts": [opt("--man", "print the manual page source (roff); view it with: qargi help --man | man -l -")],
    },
    "version": {"summary": "Print the version and the tool's root directory",
                "desc": "qargi version, or qargi --version, prints the version on the first line and \"source: DIR\", the tool's root directory, on the second. It changes nothing.",
                "scripts": [], "usage": []},
}

FROM_RUN_NOTE = ("With --from-run RUN and no SOURCE it takes a member's draft: --path .qargi-drafts/skills/NAME (a skill) or .qargi-drafts/tools/NAME.tool.json "
                 "(a tool, with the server's tool listing beside it as NAME.tools-list.json when the draft has one). The run must be in the lead's registry, verified, "
                 "and applied by qargi review apply with its apply record done (refused otherwise, exit 1, code draft-run-unverified naming the state: unregistered, "
                 "unverified, unapplied, started, built, stale-generation when the series of the verified generation is not, byte for byte, the one the apply built "
                 "(the apply record keeps its digest), moved when the "
                 "branch the apply made is no longer at its tip); the run's own applied file is never read. The draft is read from the tip the apply recorded, never "
                 "from a branch name or the member's clone: its listing is judged first (a symbolic link, a gitlink or another entry refuses it, import-tree-entry; "
                 "up to 100 files and 2 MB), and every file must lie inside the run's SCOPE (import-path-form otherwise). A tool draft with vault_ids, write_ok or a "
                 "policy other than always_ask is refused (draft-binding, draft-write-ok, draft-policy). The review, the plan and its token are those of any import; "
                 "the plan also binds the run, its generation and the tip. The record's origin is authored, with the run, generation, tip, branch and path and the "
                 "requested and the observed member, runtime and model kept apart (unknown where no lead-owned record says). It prints the scratch branch to delete "
                 "once the draft is stored: a draft is never merged. With --capability CAP and no --research, a research report the capability records is of the "
                 "registry or index candidate it was interpreted with, never of the draft: it is refused (research-entry-mismatch, differs: entry) before the run "
                 "is read, until --research names a report, held to the draft as any import holds it, or none.")
COMMIT_OPT = opt("--commit", "pin the origin at this commit, its full 40-digit id, instead of a ref (not together with --ref)", "SHA")
RESEARCH_OPT = opt("--research", "the stored research report that goes with the plan (its full 64-digit digest; qargi discover research ID --online makes one), or none; a report of another "
                   "candidate, or of entries of another kind than the pack (an MCP server's for a skill), is refused (research-entry-mismatch) before anything is planned", "DIGEST")
CAPABILITY_OPT = opt("--capability", "the capability this serves (an id of qargi capability list): it is written into the audit line and into the pack's record, and qargi capability close looks at the pack. "
                     "Without --research it selects the research report the capability records (capability interpret --candidate ID), which is then checked and bound as --research is; "
                     "it is a line of the plan, so another capability makes the token stale", "CAP")
PLAN_OUT_OPT = opt("--plan-out", "also write the plan's token, as one JSON object {token, verb, state}, to FILE, a file in a private directory (mode 700) of yours: the structured result "
                   "qargi --json reads the token from, never the review text", "FILE", "file")
IMPORT_NOTE = ("SOURCE is an https URL of a git repository (userinfo, a query, a scheme other than https, a ref that starts with - and a path with .. are refused before any process starts) or a local "
               "directory (a file for a tool). It is acquired confined, from the one ref or commit: no checkout, no hook, no filter and no configuration of the host is used; a tree with a symbolic link, a gitlink "
               "or an oversize listing is refused before a blob is read. The origin (URL, ref, commit, path, tree) is recorded with the pack, outside its content hash, and what was fetched is the baseline "
               "that a later edit is a local fork of. The review, the plan token and the owner's words are those of any import: the plan changes with the name, the origin, the ref, the path, the commit, "
               "the report and the content. A member's run is refused (member-lead-verb, exit 2) before anything is planned or fetched, on every runtime. "
               "A member's draft is never read from a working copy: a SOURCE or --path with a .qargi-drafts component, or a local SOURCE in or at a run directory "
               "that the lead's registry of runs names (a link to one too), is refused before anything is read (exit 1, code draft-live-source); take it in "
               "with --from-run RUN. A skill with scripts planned with a research report (--research) that has a flag keeps the exact content acquired readable "
               "at a private path the review names (STATE/packs/staged/TOKEN/NAME) until the plan is applied or expires; a new plan of the pack replaces it. ")
# skill and tool share one set of verbs
PACK_VERBS = {
    "new": verb("Create a pack from a template", [("NAME", "none")], [opt("--compatible", "the providers the pack works with: runtime or family names, comma separated, or any", "LIST")]),
    "import": verb("Import a pack from a directory, file or pinned git URL, after a review (a top-level .pack.json in the source is qargi's own record: ignored, not copied)", [("SOURCE", "file", True)],
                   [opt("--compatible", "the providers the pack works with: runtime or family names, comma separated, or any", "LIST"), opt("--name", "store it under this name", "NAME"),
                    opt("--ref", "the branch, tag or other ref of a git source to take (not together with --commit)", "REF"), COMMIT_OPT, opt("--path", "a subdirectory of the source", "SUB"),
                    opt("--from-run", "take a member's draft from this run (a run directory or its id) instead of a SOURCE: --path names it under .qargi-drafts/", "RUN", "dir"),
                    RESEARCH_OPT, CAPABILITY_OPT, PLAN_OUT_OPT, PLAN, APPROVED],
                   desc=IMPORT_NOTE + FROM_RUN_NOTE),
    "list": verb("List the library, or what a project and role get", [("PROJECT", "project", True), ("ROLE", "role", True)]),
    "show": verb("Show a pack", [("NAME", "pack")],
                 desc=("Prints the path, the record, the origin (the type; for a git origin its URL, ref, commit and path), the last origin check of that very origin (qargi packs outdated --online; "
                       "none of this origin when the origin changed since), the links and the review. A pack whose origin was never recorded reads \"origin: unknown\", with its source as a hint only.")),
    "seal": verb("Approve the current content of a pack (after you edited it)", [("NAME", "pack")], [opt("--compatible", "the providers the pack works with: runtime or family names, comma separated, or any", "LIST"), PLAN_OUT_OPT, PLAN, APPROVED],
                 desc=("A pack with no compatible_providers needs --compatible once; giving it again changes the declaration and the plan says so. A seal keeps the record's origin and research report, and records "
                       "the executable files it approves (exec, whose executable bit the approval then binds): a seal that only changes the declaration is no local fork. A member's run is refused "
                       "(member-lead-verb, exit 2) before anything is planned.")),
    "update": verb("Take a newer commit of a pack's origin, or record where a pack comes from", [("NAME", "pack")],
                   [opt("--ref", "take this ref of the origin instead of the one the pack was imported at (not together with --commit)", "REF"), COMMIT_OPT,
                    opt("--replace-local", "go on although the pack's files differ from the ones fetched at its origin (a local fork): the plan lists them and the update replaces them"),
                    RESEARCH_OPT, CAPABILITY_OPT,
                    opt("--set-origin", "do not update: record that the pack comes from this https git URL, at --ref or --commit (and --path), and whether its content matches the tree fetched there", "URL"),
                    opt("--path", "with --set-origin: the subdirectory of the origin that holds the pack", "SUB"),
                    opt("--online", "a tool whose origin is a registry entry (imported with --registry-entry ID): read the entry again, which it needs (research-online-needed without it); "
                        "refused for a git origin (exit 2) and for a skill"),
                    PLAN_OUT_OPT, PLAN, APPROVED],
                   desc=("Fetches the pack's confirmed origin again (the confined acquisition of qargi skill import), prints what changed (a diff of the text files, scripts first; a review line that is new is marked) "
                         "and a plan token that covers the old approval, the old origin, the new commit and content, the report and the replace intent; a diff of more than 400 lines is "
                         "not printed, and the new content is kept for reading in a private directory it names until the plan is applied or expires. With --plan and --approved it replaces the pack as one "
                         "transaction under the library's lock: the plan is made again from the library as it is, so an apply whose old approval moved is refused as plan-stale, and an interrupted one is completed "
                         "or rolled back by the next verb that takes the lock. Nothing is linked or rendered by it. When the origin holds the same commit and content it says so and plans nothing.\n"
                         "It refuses, before anything is fetched: a pack whose content differs from its approval (library-drift, library-unapproved); a pack with no origin to fetch (origin-none: created here, "
                         "copied from a directory or authored from a run) or whose origin was never confirmed (origin-unconfirmed: a record made before origins were recorded, shown as origin unknown, or one restored by qargi import, shown as restored); "
                         "a pack that qargi ships (qargi packs seed updates those); and a local fork, unless --replace-local is given (library-local-fork).\n"
                         "With --set-origin URL (and --ref REF or --commit SHA, and --path SUB where the pack lies in a subdirectory) nothing is replaced: the origin is fetched, compared with the pack, and recorded "
                         "as the pack's origin with the fetched files as its baseline; the plan says whether the pack matches that tree or is a local fork of it, and its content and approval stay as they were. "
                         "This is how a pack of unknown origin becomes one that update and packs outdated can follow.\n"
                         "A tool imported with --registry-entry ID --online has a registry origin: qargi tool update NAME --online reads the draft file it was imported from again (confined, as at the import) "
                         "and takes it through the gate of the import again: the draft rules, the entry read again, its server compared with the draft's endpoint (research-entry-mismatch otherwise). "
                         "The plan binds the entry's id, version and digest as the import's does, so an entry that moves before the apply makes it plan-stale, and the diff and the review are shown as "
                         "for a git origin; --ref and --commit go with a git origin only. Both forms are the lead's: a member's run is refused (member-lead-verb, exit 2) before "
                         "anything is read or fetched, and the guard refuses them too."),
                   examples=["qargi skill update pdf-tools --ref v2", "qargi skill update pdf --set-origin https://example.com/a/b.git --ref main"]),
    "link": verb("Attach a pack at a scope", [("NAME", "pack")],
                 [opt("--scope", "where it applies", "SCOPE", ("user", "user-role", "project", "project-role")),
                  opt("--project", "for the project scopes", "PROJECT", "project"), opt("--role", "for the role scopes", "ROLE", ROLES)]),
    "unlink": verb("Detach a pack from a scope (same options as link)", [("NAME", "pack")],
                   [opt("--scope", "the scope it was linked at", "SCOPE", ("user", "user-role", "project", "project-role")),
                    opt("--project", "the project", "PROJECT", "project"), opt("--role", "the role", "ROLE", ROLES)]),
    "enable": verb("Re-enable a pack for a role that opted out", [("PROJECT", "project"), ("ROLE", "role"), ("NAME", "pack")]),
    "disable": verb("Opt a role out of a pack", [("PROJECT", "project"), ("ROLE", "role"), ("NAME", "pack")]),
    "effective": verb("List what a role gets", [("PROJECT", "project"), ("ROLE", "role")]),
    "check": verb("Review, drift and missing packs of a role", [("PROJECT", "project"), ("ROLE", "role")]),
    "remove": verb("Delete a pack", [("NAME", "pack")], desc="Refused while it is linked. The pack and its record are archived first in <state>/runs-archive, read back, and named in the output with the command that restores them; when that cannot be done, nothing is removed."),
}
USER_OPT = opt("--user", "record it for every project instead of this one")
SKILL_VERBS = dict(PACK_VERBS)
SKILL_VERBS["accept"] = verb("Accept a skill a session loads that qargi does not manage", [("PROJECT", "project"), ("NAME", "none")], [LOCAL_TARGET, USER_OPT, PLAN, APPROVED],
    desc=("Finds NAME among the skills a session opened in the project's checkout would load (the checkout, the render and the user's skills directory; "
          "see qargi packs check) and applies only to one that is unmanaged or drifted. Without --plan it prints the same review as skill import "
          "(files, scripts, URLs, network commands, secret findings) and a plan token that covers project, runtime, target, composed definition, scope, name and content hash. With "
          "--plan and --approved it records the name, the content hash, the path and your words in the acceptances file, for this project or, with "
          "--user, for every project, and writes an audit line. An accepted skill shows as accepted in packs check; if its content changes it shows "
          "as drifted and packs check exits 1. qargi skills, excluded skills and skills already accepted are refused with the reason. A local "
          "member's guard refuses it. --target selects an eligible local runtime; omitted uses the member runtime. Approvals belong to resource/provider/name, "
          "including --user approvals; another runtime's record and unowned records accept nothing for the selected runtime."))
SKILL_VERBS["unaccept"] = verb("Remove the acceptance of a skill", [("PROJECT", "project"), ("NAME", "none")], [LOCAL_TARGET, USER_OPT, PLAN, APPROVED],
    desc=("Gated like accept. Removes only the record: the skill itself is not touched and shows as unmanaged again. Refused when there is no such "
          "acceptance in that scope. The token binds the exact provider-owned record and scope, so replacement needs a fresh plan. Revocation remains available "
          "after skills capability, verification or project layout is lost, when runtime/target identity is valid and unambiguous. Removed or ambiguous definitions refuse."))
SKILL_VERBS["check"] = dict(PACK_VERBS["check"], desc=(
    "After its own lines it prints one line per skill that qargi ships (packs/baseline.json) whose copy in your library has another content hash than "
    "the shipped pack: stale skill NAME, the two hashes, and the command that takes the shipped text (qargi packs seed for an untouched older shipped "
    "copy; for an edited copy or one of your own with that name, unlink it, qargi skill remove NAME, then qargi packs seed). The lines only report: they "
    "change nothing and do not change the exit status."))
SKILL_VERBS["lint"] = verb("Check one skill directory: the strict reader of its front matter and the review (read only)", [("DIR", "dir")],
    [opt("--name", "the pack name the skill is meant to have (default: the directory's name); the front matter's name must equal it", "NAME"),
     opt("--json", "print the findings of the strict reader as one document of kind qargi-skill-check, and nothing else, on standard output; the refusal and the lines of the review, when one fails, go to standard error, and the exit status is the same")],
    desc=("Prints the findings of the one strict reader of the front matter (lib/skill_meta.py: FAIL FILE:LINE [RULE] text, or NOTE for a key "
          "outside the portable set, then the counts), the refusal skill-meta-invalid for the first one that fails, then the review an import gives the "
          "directory (the front matter, the text policy, nested records, the files, scripts, URLs and network commands mentioned, secrets), and a last "
          "line skill lint: ok or fail; it exits 1 when either fails. It reads the one directory, which it does not follow if it is a link, and changes "
          "nothing, so a member may run it: it is the check of a skill draft's task (.qargi-drafts/skills/NAME)."),
    examples=["qargi skill lint .qargi-drafts/skills/NAME --name NAME"])
SKILL_VERBS["effective"] = verb("List what a role gets", [("PROJECT", "project"), ("ROLE", "role")],
    [opt("--runtime", "answer for a run of the role on this runtime (a runtime name, not a family): the packs are matched against it, not against the project's own runtime", "NAME")],
    desc=("Prints the skills the role gets, one per line, then a line skipped skill NAME: why for each linked one whose compatible_providers do not match. "
          "Without --runtime the packs are matched against the project's own runtimes (local and cloud), as for a session of the project; when the project has extra "
          "runtimes a note on standard error names them, since a run on one of them selects by that runtime. With --runtime NAME it prints the selection a member "
          "run of the role on NAME makes, by the same steps as prepare (the links, the role's packs_off, each record's declaration matched against NAME), without "
          "preparing one, and a note on standard error: whether NAME is the project's own runtime, an extra one or neither, and whether member skills are delivered "
          "to its runs. Approval, review and drift are not checked here (qargi skill check; prepare refuses on them). An unknown runtime or a family name exits 2."),
    examples=["qargi skill effective myproject review --runtime codex"])
COMMANDS["skill"]["verbs"] = SKILL_VERBS
TOOL_LIST = opt("--tool-list", "the server's own tool listing, saved to a file (the JSON result of MCP tools/list): the review also judges the pack's tools by it", "FILE", "file")
TOOL_VERBS = dict(PACK_VERBS)
TOOL_VERBS["import"] = dict(PACK_VERBS["import"], opts=PACK_VERBS["import"]["opts"] + [
    TOOL_LIST,
    opt("--registry-entry", "the registry entry the draft FILE was written for (SOURCE:NAME, as qargi discover install prints it): the entry is read again "
        "and its server compared with the draft's endpoint", "ID", "entry"),
    opt("--online", "with --registry-entry: let the import read the entry from its registry (research-online-needed without it)"),
    opt("--draft", "FILE is a tool draft (as qargi discover install prints it for a catalog entry): apply the draft rules, no vault_ids, no write_ok and "
        "every policy always_ask, before any plan (draft-binding, draft-write-ok, draft-policy)")],
    desc=(IMPORT_NOTE + FROM_RUN_NOTE + " With --tool-list FILE a tool that the listing does not annotate readOnlyHint true, or does not name, may not be always_allow or auto unless "
          "the pack sets write_ok; a tool annotated destructiveHint true is reported. The sha256 of the listing and what it says of each tool of the "
          "pack are kept in the pack's record (tool_list) and are part of the content hash and of the plan token. qargi reads the file and never "
          "contacts a server. "
          "With --registry-entry ID --online it takes the draft of a registry's MCP server that qargi discover install wrote, the command that "
          "install prints: a member's run is refused, then a call without --online (research-online-needed), then a draft with vault_ids, write_ok "
          "or a policy other than always_ask (draft-binding, draft-write-ok, draft-policy), each before any request. The entry is then read again "
          "from its registry (the hosts of catalog/sources.json only, audited), and the draft's endpoint must be on the server the entry gives: "
          "the scheme, the host and the port are compared, the path is printed for you to review (another server: research-entry-mismatch). The "
          "plan binds the entry's id, version and digest, so an entry that changes before the apply makes it stale, and the record keeps the origin "
          "registry (source, entry, id, version, remote URL, fetch time, entry digest) as read then: an edit of the draft does not change it. A "
          "research report given with --research must be of that entry as read then: its source and name, the repository it names and, where both "
          "give one, its version (another: research-entry-mismatch). Without --registry-entry a tool has no entry id, recorded or given, and its server "
          "alone cannot tell two entries of one server apart: a research report that names an entry is refused for it (research-entry-mismatch, "
          "moved: entry), and one that names none is held to the server of the tool's endpoint."),
    examples=["qargi tool import x.tool.json --registry-entry mcp-registry:io.example/x --online --compatible any"])
TOOL_VERBS["update"] = dict(PACK_VERBS["update"], opts=PACK_VERBS["update"]["opts"] + [TOOL_LIST],
    desc=(PACK_VERBS["update"]["desc"] + "\nWith --tool-list FILE the tools are judged by the server's own listing (see tool import); without it the record's listing stands only while "
          "the tool's endpoint is the one it was taken for, and a tool added since counts as not listed."),
    examples=["qargi tool update files --ref v2 --tool-list files.tools-list.json"])
TOOL_VERBS["seal"] = dict(PACK_VERBS["seal"], opts=PACK_VERBS["seal"]["opts"] + [TOOL_LIST],
    desc=(PACK_VERBS["seal"]["desc"] + " --tool-list FILE judges the tools by the server's tool listing (see tool import) and replaces what the record "
          "keeps of it; without the option the record's stands, and a tool added since then counts as not listed."))
TOOL_VERBS["lint"] = verb("Review one tool pack file; with --draft also the rules of a tool draft (read only)", [("FILE", "file")],
    [opt("--draft", "also apply the rules every tool draft starts with: no vault_ids, no write_ok and every policy always_ask")],
    desc=("Prints the review an import gives the file, for a pack whose origin is not recorded (the document, the tools and their policies, the endpoint, the "
          "vault bindings, secrets), and exits 1 when it fails. With --draft each draft rule the file breaks is printed as its refusal: draft-binding (vault_ids "
          "holds a binding), draft-write-ok (write_ok is set) and draft-policy (a policy other than always_ask). The owner adds a binding or raises a policy "
          "afterwards by an edit and qargi tool seal, whose review shows the change. It reads the one file, which it does not follow if it is a link, and "
          "changes nothing, so a member may run it: it is the check of a tool draft's task (.qargi-drafts/tools/NAME.tool.json)."),
    examples=["qargi tool lint .qargi-drafts/tools/NAME.tool.json --draft"])
COMMANDS["tool"]["verbs"] = TOOL_VERBS

MEDIUM_STATES = ("An item of a medium reaches three states, which are never merged: checked (a mechanical check ran and its exit status decided), judged (a pinned judge "
                 "scored it against a pinned rubric; a judge may block an item, never accept it) and accepted (your own decision). A check decides checked, a "
                 "judge's record (medium judge, then judge-record) says judged, and no verb records an acceptance yet. The word a lead's re-run of a code check "
                 "earns is not used for a medium.")
COMMANDS["medium"] = {
    "summary": "The medium packs: output beside code, its spec, its mechanical checks and its judges",
    "desc": ("A medium pack describes one kind of output beside code as data: how it is produced "
             "(mode patch: the text goes through the patch chain unchanged), the shape of the production spec a member writes (spec.schema.json), the checks "
             "that decide it mechanically, the judges and their rubrics with anchors, how you review it, that acceptance is yours, "
             "what may leave the machine (egress) and its rights fields. A medium is a directory in the pack library (packs/media/NAME), approved by content "
             "hash like a skill; it comes in through qargi packs seed (import, seal and link of a medium are a later stage). A pack never holds a credential, "
             "never sets its own cap and never accepts its own output: the validator refuses a key that looks like any of them. " + MEDIUM_STATES + " "
             "list, show, check and lint read and change nothing, so a member and a coordinator may run them; judge, judge-record and judged are the lead's, "
             "and a member's guard refuses them and any other medium verb. "
             "The format is docs/skills-tools-and-memory/media.md."),
    "scripts": ["medium.py", "medium_judge.py"],
    "verbs": {
        "list": verb("List the medium packs of the library: name, version, mode, approval and description (read only)", [],
                     desc=("One line per medium of QARGI_CONF/packs/media. The approval is approved, drift (the content is not the approved content) or unapproved. "
                           "A pack that breaks a rule of the format shows its approval and its count of findings (invalid) and none of its fields, as one may be "
                           "a value the secret scan flags: qargi medium show NAME prints the findings.")),
        "show": verb("Show one medium pack: what it produces, its checks, judges, review, acceptance, egress, rights and approval (read only)", [("NAME", "none")],
                     desc=("Each check is shown with whether it gates or only reports (a reading level reports unless the pack declares bounds and gate). The judges "
                           "are shown with their scale, the score below which an item is blocked, the count of anchors of each verdict and the criteria a judge scores. "
                           "When the pack breaks a rule of the format its approval and each finding, as an invalid line, are printed, none of its fields (a "
                           "declaration that is not the format is never formatted, and a field may be a value the secret scan flags), and the exit status is 1.")),
        "check": verb("Check a spec file against a medium: its schema, then the medium's mechanical checks (read only)", [("NAME", "none"), ("SPEC_FILE", "file")],
                      [opt("--json", "print one document of kind qargi-medium-check (qargi help json qargi-medium-check) and nothing else on standard output; the exit status is the same")],
                      desc=("The spec file is read once, by descriptor, each part of its path opened without following a link: a symbolic link anywhere in "
                            "the path, a file with a second name, anything but a regular file and a file over 1 MiB are refused (exit 1). "
                            "The pack is read the same way, bounded, and copied into a private temporary directory; the copy must match the pack's approval (its content hash, the executable "
                            "files included), else the refusal medium-unapproved and nothing runs; a pack that breaks a rule of the format is the refusal medium-invalid. "
                            "In a member's run a medium that declares an executable check is the refusal medium-member-exec, whatever configuration the run names: "
                            "the member can choose and fill that library, so its approval vouches for itself; the lead checks the spec from its own session. "
                            "Then the spec is checked against the medium's spec.schema.json (the check schema, always first) and, when it matches, each check "
                            "medium.json declares, in order: a built-in one (count, words, derived-text, reading-level, names-consistent, plain-text, with its parameters "
                            "from medium.json) or an executable of the pack's checks/ directory that the approval names. An executable check is not run in this "
                            "stage (not-run, with the reason), so the spec of a medium with one is not checked: no network is not enough, as it would still read "
                            "and write the host's files and sockets with your permissions, and no runner here gives it only the approved inputs, a scratch of its "
                            "own and nothing else of the host. A check that gates passes or fails; one that does not reports. "
                            "The last line says checked when every check that gates passed, else not checked, then judged: no and accepted: no. Exit 0 when the "
                            "spec is checked, 1 when it is not or the pack is refused, 2 on a usage error. It writes nothing but its temporary directory, which it removes. "
                            + MEDIUM_STATES),
                      examples=["qargi medium check storybook book.json", "qargi medium check storybook book.json --json"]),
        "lint": verb("Check one medium pack directory against the format (read only)", [("DIR", "dir")],
                     [opt("--name", "the pack name the directory is meant to have (default: its base name); medium.json's name must equal it", "NAME")],
                     desc=("The one validator of the format: medium.json against lib/medium-schema.json (unknown fields are refused at every level), no key that "
                           "names a credential, a cap or an acceptance the pack gives itself, mode render with generator_needs and mode patch without, spec.schema.json "
                           "in the schema subset the validator reads, each check built in with valid parameters or an executable under checks/, every executable a "
                           "declared check, each judge with a rubric, a judge prompt and anchors of both verdicts the spec schema accepts, a plain-text review template, "
                           "and no control, bidi or invisible formatting character in any text (by Unicode category). It prints FAIL FILE [RULE] text per finding, then medium lint: ok or fail, and the "
                           "refusal medium-invalid for the first finding (exit 1). It reads the one directory and changes nothing."),
                     examples=["qargi medium lint DIR"]),
        "judge": verb("Prepare a judge: a read-only review run that scores a spec against one rubric of the medium (the lead's)", [("NAME", "none"), ("SPEC_FILE", "file")],
                      [opt("--rubric", "the rubric the judge scores against (a judge of medium.json)", "ID"),
                       opt("--scratch", "where to put the run, as for qargi local prepare", "DIR", "dir"),
                       opt("--profile", "the profile to dispatch the judge under (default the review role's own)", "NAME"),
                       opt("--repo", "the stored project's repository the run is prepared from (default: the work tree of the current directory)", "DIR", "dir"),
                       opt("--base", "the branch the run's clone is cut from (default: the project's roles.review.base, else its first long-lived branch)", "BRANCH"),
                       opt("--producer", "the runtime that produced the spec, when known: the record says whether the judge is of the same family", "RUNTIME")],
                      desc=("The spec is read as medium check reads it and must pass the schema step (a spec the schema refuses is never judged). The rubric, its "
                            "judge prompt and its anchors are read from a private copy of the approved pack (medium-unapproved, medium-invalid as for check). The "
                            "brief holds the rubric, the prompt, the anchors and the candidate, shuffled under neutral ids (item-1, item-2 ...), "
                            "without labels, and the closed answer schema: per item its id, a score per criterion, the verdict pass or block and quotes from the "
                            "item. It holds nothing of how the spec was made. The run is prepared through qargi local prepare, role review (read-only), DONE "
                            "qargi review check ../out (the qargi that prepares the run, by its path), with the brief as its task. The key of the brief (which id is an anchor) is not written while the judge "
                            "works: the order comes from a seed that is an HMAC of a nonce under the lead's salt (STATE/media/judge/salt, mode 600), and the "
                            "pending file (STATE/media/judge/pending, named by an HMAC of the run's path) keeps the pins, the nonce, the candidate's text and a "
                            "commitment to the key; judge-record rebuilds the key and records only when it matches. A process of the lead's user can still read "
                            "the salt and the pack's anchors: see media.md. It prints RUN, the pins, how to start the run and then qargi local verify RUN "
                            "(the report counts only once verify saved it) and qargi medium judge-record RUN. A judge is advice: it may block an item and never accepts one. A member's run is refused (exit 2)."),
                      examples=["qargi medium judge storybook book.json --rubric age-fit-continuity --scratch ~/.cache/qargi-runs"]),
        "judge-record": verb("Record a judge's answer: validate it against the closed schema and append it to the lead's judge log (the lead's)", [("RUN", "dir")],
                             [opt("--json", "print the record, one document of kind qargi-medium-judge (qargi help json qargi-medium-judge), and nothing else on standard output")],
                             desc=("RUN must be the run medium judge prepared for the brief (its lifecycle identity, prepared request and registry line as judge "
                                   "pinned them), a read-only review of the pinned profile that a qargi local verify passed; the report is the one that verify "
                                   "saved of the run's output, never a file at RUN/out/report.md, and anything else records nothing. It takes the report's one "
                                   "fenced block marked json. The answer is refused (medium-judge-answer, exit 1, nothing "
                                   "recorded) when there is no such block, or any other fenced block (of backticks or tildes, of any length), when it is not one "
                                   "strict JSON document, when it has a field outside the "
                                   "schema or misses one, when an item of the brief is missing or answered twice, when a score is off the scale, when a verdict does "
                                   "not follow from the lowest score, when a criterion scored below the top has no quote, or when a quote is not text of its item: "
                                   "the item's own characters after Unicode NFC alone (no space collapsed or trimmed), at least 8 of them unless it is a "
                                   "whole text of the item. "
                                   "Free text is never shown as a verdict. Every anchor must get its expected verdict for the candidate's verdict to count: then the "
                                   "result is judged pass or judged block, else uncalibrated (neither). One record is appended to STATE/media/judge/judged.jsonl "
                                   "(O_APPEND under an flock, fsynced, never rewritten), and a run is recorded once. The record pins the profile, runtime, family, the "
                                   "model asked for and the model reported (unknown: no runtime reports one), the rubric's hash, the judge prompt's hash, the spec's "
                                   "sha256 and the seed, and says different-family, same-family or unknown against the producer. The last line is the state: "
                                   "judged: pass|block|uncalibrated (anchors N/M) rubric R@HASH model X. A member's run is refused (exit 2)."),
                             examples=["qargi medium judge-record RUN", "qargi medium judge-record RUN --json"]),
        "judged": verb("List the judge records of a medium, of one spec when SPEC_SHA is given (the lead's; reads only)", [("NAME", "none"), ("SPEC_SHA", "none", True)],
                       desc=("One line per record of the lead's judge log, oldest first: when, the rubric and its hash, the spec's sha256, judged pass, block or "
                             "uncalibrated, the anchors that got their verdict, the model asked for, the independence and the run. SPEC_SHA is a hex prefix of a "
                             "spec's sha256 (4 to 64 digits). It writes nothing, and a member's run is refused (exit 2). Each line of the log is read against the registry file of its kind and the "
                             "rules of a record; a log with any other line is damaged: it is reported (exit 1, the line and why) and nothing is listed."),
                       examples=["qargi medium judged storybook", "qargi medium judged storybook 3f2a9c"]),
    },
}

# The artifact store (lib/artifact.py): the bytes of a medium's binary items on the lead's side, a text pointer in git for each
COMMANDS["artifact"] = {
    "summary": "The lead's store of a medium's binary items, and the check of a pointer to one",
    "desc": ("A binary item of a medium (an image in this stage) never goes into git or into a patch. A small text pointer does, at PATH.pointer.json "
             "(kind qargi-artifact-pointer: the item's path, sha256, size, media type, the production record's sha256 or null, and the digests it was derived "
             "from), and goes through the patch chain unchanged; the bytes live in the lead's store, STATE/artifacts (mode 700), as "
             "sha256/AB/REST (mode 400), found by their sha256, so an item you keep outlives the run it came from and its cleanup. import, show and list are "
             "the lead's; check is open to a member, which checks there only the form of a pointer of its own clone and never reads the store: the lead runs "
             "qargi artifact check on the pointer, at verify or after review apply. The words are checked and not checked: an item of the store is not "
             "judged and not accepted by any verb here. No verb deletes an object (retention is a later stage). The page is "
             "docs/skills-tools-and-memory/artifacts.md."),
    "scripts": ["artifact.py"],
    "verbs": {
        "import": verb("Import a file into the artifact store by its content, and record the import in the index (the lead's)", [("FILE", "file")],
                       [opt("--media-type", "what the bytes are: image/png, image/jpeg or image/webp (each with a size bound of 32 MiB); the bytes must parse as it", "T"),
                        opt("--from-run", "the run the file came from, recorded in the index (a run id, or its directory, of which the name is kept)", "RUN"),
                        opt("--production-record", "the sha256 of the record of how the item was made, recorded in the index", "SHA256")],
                       desc=("FILE is read once by descriptor: no symbolic link anywhere in its path, a regular file of one name (a link, a FIFO, a device and a "
                             "file with a second name are refused before a byte is read), at most the bound of its media type, and the descriptor must still be "
                             "the entry lstat judged and unchanged by the read. The bytes read are parsed as the media type (the checks of qargi artifact check), "
                             "hashed and kept: written to a temporary file in the store, fsynced, mode 400, and linked into place in one step, which never "
                             "replaces a file. An object already there is read again and must hash to its name (stored: present); it is never written over. "
                             "Each import, a present one too, appends one line to STATE/artifacts/index.jsonl (time, sha256, size, media type, width, height, "
                             "run, production record, new or present) by one write under an flock, O_APPEND, fsynced; a damaged index gets nothing and no "
                             "object is stored. It prints stored or present with the sha256, then the fields of the pointer to commit. Exit 0, 1 when the "
                             "file or the store refuses it, 2 on a usage error or in a member's run."),
                       examples=["qargi artifact import out/page-1.png --media-type image/png --from-run qargi.Ab12Cd"]),
        "check": verb("Check a pointer file: its form and name, and in the lead's session the object in the store, its size and its format (read only)",
                      [("POINTER_FILE", "file")],
                      [opt("--medium", "also check the pointer's media type against the media types the medium renders (produce.output_media_types) and the image's width and height against the "
                                       "bounds of the medium's generator_needs.constraints (the medium must be approved, as for qargi medium check)", "NAME"),
                       opt("--json", "print one document of kind qargi-artifact-check (qargi help json qargi-artifact-check) and nothing else on standard output; the exit status is the same")],
                      desc=("The pointer file is read by descriptor as import reads a file (at most 64 KiB) and checked in order: pointer (the form of kind "
                            "qargi-artifact-pointer, exactly its fields, a size within its media type's bound), name (the file is the item's path with "
                            ".pointer.json added), store (the object of that sha256 is in STATE/artifacts and hashes to it), size, and format (the bytes parse "
                            "as the media type with the standard library: PNG signature, IHDR first with valid fields and every chunk's CRC, IDAT, IEND last; "
                            "JPEG SOI, the segments, one SOF with its width and height, the scan, EOI last; WebP RIFF and its size, WEBP, chunks that fill the "
                            "file, VP8, VP8L or VP8X with its dimensions). The width and height are reported. The last line says checked when every check passed, "
                            "else not checked, then judged: no and accepted: no. In a member's run the store is never read: the pointer must be a file of the "
                            "run's own clone (else exit 2), store, size and format are not-run, the state is not checked, and the exit status is 0 when the "
                            "pointer's form and name pass; the lead runs the check on the pointer itself. Exit 0 when checked, 1 when not, 2 on a usage error."),
                      examples=["qargi artifact check images/page-1.png.pointer.json", "qargi artifact check images/page-1.png.pointer.json --medium storybook --json"]),
        "show": verb("Show one object of the artifact store: its size, media type, dimensions, whether it still hashes to its name, and its imports (the lead's; reads only)",
                     [("DIGEST", "none")],
                     desc=("DIGEST is the object's full sha256. The object is read by descriptor and hashed again; the index lines that name it are listed, oldest "
                           "first. Exit 0 when the object is there and hashes to its name, 1 when it is missing, changed or unknown, 2 on a usage error or in a "
                           "member's run. It writes nothing."),
                     examples=["qargi artifact show DIGEST"]),
        "list": verb("List the objects of the artifact store, by the index (the lead's; reads only)", [],
                     desc=("One line per object, in the order of its first import: sha256, size, media type, width x height, the time of the first import, the "
                           "number of imports, the run, and MISSING when the object is gone from the store. A damaged index is reported (exit 1, the line and "
                           "why) and nothing is listed. It writes nothing; a member's run is refused (exit 2)."),
                     examples=["qargi artifact list"]),
    },
}

COMMANDS["generator"] = {
    "summary": "The generator packs: a media service as data, its units, prices and rights",
    "desc": ("A generator pack describes one media service (an image, speech, audio or text model behind an API) as data: the hosts it is called at, its models "
             "(each with the date a real call answered with it, null until then, and a source), the unit of its use that the lead's meter counts (image, character, "
             "second or token) and how the worst case of a request is computed from its parameters, its list prices (an estimate as of a date, never a cap and never "
             "what a call cost), which fields of its answer report usage or cost, its limits, the credential it needs (a reference by name, never a value), what "
             "provenance its output carries, its terms (commercial use, training licence, opt-out, children's content, required disclosure, each with its address and "
             "the date it was read), the rights decision made from them (go, conditional or no-go, with its conditions), what is recorded for each item and which "
             "parts of a request the service receives. It is not a runtime: a media model hosts no agent, so it has no tier and no effort. A generator is a directory "
             "in the pack library (packs/generators/NAME), approved by content hash like a skill; it comes in through qargi packs seed (import, seal and link of a "
             "generator are a later stage). A pack never holds a credential, never sets a cap and never accepts an output: the validator refuses a key that looks "
             "like any of them, and a value that looks like a secret. Nothing here makes a call or spends: the paid call, its cap and the acceptance of its output "
             "are later stages, and the lead's and yours. list, show and lint read and change nothing, so a member and a coordinator may run them; a member's guard "
             "refuses any other generator verb. A pack is at schema 2; schema 1 is retired and refused. It may state the broker rules generator-rules/1 (optional: "
             "the typed request fields, the units derivation and the usage roles the render broker prices and bounds a request from); a pack without them is valid "
             "and cannot be rendered through the broker. The format is docs/skills-tools-and-memory/generators.md."),
    "scripts": ["generator.py"],
    "verbs": {
        "list": verb("List the generator packs of the library: name, version, modality, unit, rights decision, approval and description (read only)", [],
                     desc=("One line per generator of QARGI_CONF/packs/generators. The approval is approved, drift (the content is not the approved content) or "
                           "unapproved. A pack that breaks a rule of the format shows its approval and its count of findings (invalid) and none of its fields, as one "
                           "may be a value the secret scan flags: qargi generator show NAME prints the findings.")),
        "show": verb("Show one generator pack: service, models, unit, price table (an estimate), usage report, limits, terms, rights decision and approval (read only)", [("NAME", "none")],
                     desc=("The price table is printed as an estimate as of its date, with its source: a list price read on that date, which the vendor can change, "
                           "never a cap and never what a call cost; a promotion is shown with its end date and is not in the estimate. The rights decision is printed "
                           "with its conditions, and each term with its address and the date it was read. A model that no real call has answered with is shown as "
                           "not verified. When the pack breaks a rule of the format its approval and each finding, as an invalid line, are printed, none of its "
                           "fields, and the exit status is 1. After the units line a broker block is printed: the broker rules generator-rules/1 the pack states "
                           "(request fields, units, usage, limits), with a note that the pack carries no qualification state, or that it states none and cannot be rendered "
                           "through the broker.")),
        "lint": verb("Check one generator pack directory against the format (read only)", [("DIR", "dir")],
                     [opt("--name", "the pack name the directory is meant to have (default: its base name); generator.json's name must equal it", "NAME")],
                     desc=("The one validator of the format: generator.json against lib/generator-schema.json (unknown fields are refused at every level), no key that "
                           "names a credential (credential.credential_ref, a name, excepted), a cap or an acceptance, no value that looks like a secret, hosts as exact "
                           "hostnames, every source with its address and the date it was read, the enforced unit and the worst-case formula agreeing with the "
                           "modality and the price table, a rights decision that agrees with the terms and names its conditions, what is recorded per item (the plan "
                           "tier and the date the terms were read among it), and no control, bidi or invisible formatting character in any text (by Unicode category). "
                           "The schema is 2: a pack at schema 1 is refused with the way to move it. The broker rules generator-rules/1 are optional: a rules version, rule "
                           "kind, field type or parameter the broker cannot run is refused (PACK_UNSUPPORTED in the finding), and a pack without rules passes with the note "
                           "\"no broker rules: cannot be rendered through the broker\", printed before the verdict. It "
                           "prints FAIL FILE [RULE] text per finding, then generator lint: ok or fail, and the refusal generator-invalid for the first finding (exit 1). "
                           "It reads the one directory and changes nothing."),
                     examples=["qargi generator lint DIR"]),
    },
}

RENDER_PROJECT = opt("--project", "the stored project whose render answers (render.owner, render.broker) the verb reads; without it QARGI_PROJECT, else the project whose repository holds the current directory", "NAME", "project")
COMMANDS["owner"] = {
    "global_opts": False,   # the command takes its own --json (the verb says so): help and completion do not offer the global one
    "summary": "Show the owner signers file and what each line is accepted for",
    "desc": ("The owner's hardware security keys (sk-ssh-ed25519 and sk-ecdsa-sha2-nistp256) and software ssh-ed25519 keys sign release tags, release files and grants; "
             "lib/owner_sig.py is the one place that accepts them. Which keys are accepted is the owner signers file: /etc/qargi/owner_signers when it exists "
             "(root-owned, which this user cannot rewrite), else owner_signers in the qargi home (unprotected: this user can rewrite it). It is read once per verb "
             "without following a link, and refused when a directory or the file is unsafe. This command only reads: it changes no file, writes no audit line and never asks for a key."),
    "verbs": {
        "signers": verb("Show the owner signers file (status)", [("SUBCOMMAND", "none")],
                        [opt("--project", "check each line against this stored project's owner answers: its principal must be owner.principal and an sk key's application the one its row asks for (owner.application for git and qargi-release-file/1, owner.grant_application for grants)", "PROJECT", "project"),
                         opt("--json", "print one JSON object (kind qargi-owner-signers-status): path, protected, sha256, checked_at, project, answers_checked and, for each line, line, principal, key_type, key_fingerprint, application, software_key, namespaces, valid_before and accepted (for git, qargi-release-file/1 and grants: namespace, accepted, why)")],
                        desc=("`status` prints the location used and whether it is protected (the file under /etc/qargi) or unprotected (the file of the qargi home), the sha256 of the bytes read (the digest every "
                              "owner receipt carries, to compare with the repository's OWNER_SIGNERS variable), and for each line its principal, key type, fingerprint (and application for an sk key), namespaces and valid-before "
                              "(UTC), and whether the line would be accepted now for git (tags and the bootstrap commit), qargi-release-file/1 (release files) and grants (qargi-grant/1), each with the reason when it is not: "
                              "the namespace is not listed, the key type does not sign it (a software key never signs a grant), valid-before has passed, and with --project the principal or the application is not the project's. "
                              "Without --project neither is checked, and the output says so. "
                              "Exit 0 when the file was read; 1 when it is refused (nothing on standard output; the refusal code and the reason on standard error: signers-missing, signers-unsafe, signers-grammar or signers-not-distinct, "
                              "the last when a line holds the key of an automated signer); 2 for a wrong call or a project that is not stored."),
                        examples=["qargi owner signers status", "qargi owner signers status --project acme", "qargi owner signers status --json"]),
    },
}

COMMANDS["render"] = {
    "global_opts": False,   # the command refuses --json: help and completion do not offer the global options
    "summary": "The lead's render gate: send a medium's item to the broker, verify what returns",
    "desc": ("The lead's side of the render broker protocol (draft revision 18). The owner signs a render envelope (render-envelope/1: the generator pack, "
             "the model, the unit, caps, bounds, hosts and a validity window) with the SSH key the project pins as render.owner, naming this gate's key (qargi "
             "render key) and the broker's key (render.broker.key). The broker holds the provider's key and the one meter; qargi decides the work, signs "
             "each launch with its gate key, journals each intent before its first launch, and audits every receipt the broker signs: its signature, its "
             "schema, the envelope, the sequence (a gap is caught up from the broker's history, a fork stops), the journal, and output bytes against "
             "their signed digest. A check that fails is an owner alert: the gate journals and sends a render-stop/1, prints an alert block on standard "
             "error, writes the line render-alert to the audit log, refuses every further launch under the envelope until the broker acknowledges the "
             "stop, and the verb exits 4. The broker is the command render.broker.command, run once per request (no shell, a fixed environment, the "
             "signed request on standard input, the answer on standard output, bounded in bytes); a command that fails, runs past "
             "render.broker.timeout_seconds or writes too much is the broker unreachable: the work waits (exit 75), and qargi render retransmit sends the "
             "journaled launch again, byte for byte. The gate's state is STATE/render-gate/gate_ed25519 (its private key) and STATE/render-gate/envelopes (each "
             "envelope kept, its intent journal and its verified receipts), which a member's guard seals. Every verb is the lead's: a member's guard refuses "
             "them and the verbs refuse a member's run themselves (exit 2). ENVELOPE is an envelope's id or a prefix of at least 8 hex digits of its digest. "
             "Exit 0 done, 1 refused (nothing sent, or the broker refused it), 2 usage or a member's run, 4 an owner alert, 70 a document that breaks its "
             "registry file, 75 the broker cannot be reached. No real call is made yet: the transport to the broker is not agreed, and the tests drive "
             "a fake broker. The page is docs/skills-tools-and-memory/rendering.md."),
    "scripts": ["render_verbs.py", "render_adapter.py"],
    "verbs": {
        "key": verb("Print the gate's public key and key id, which the owner names in an envelope (made on first use; the lead's)", [],
                    desc=("The gate's Ed25519 key is made on first use at STATE/render-gate/gate_ed25519 (unencrypted OpenSSH format, mode 600 in a directory of "
                          "mode 700; a key file that is a link, has a second name or is open to others is refused). The verb prints the public line, the key "
                          "id (SHA256:...) and the gate_key member an envelope names it with. The private part is never printed."),
                    examples=["qargi render key"]),
        "envelope": verb("Keep an owner-signed envelope after verifying it, list the envelopes kept, or show one with its state (the lead's)",
                         [("ACTION", ("add", "list", "show")), ("FILE|ENVELOPE", "file", True)], [RENDER_PROJECT],
                         desc=("add FILE reads a render-envelope/1 (at most 1 MiB, by descriptor) and verifies it: the wire rules and the closed schema "
                               "(MALFORMED), the owner's SSHSIG in the namespace render-envelope against render.owner (OWNER_SIGNATURE, OWNER_NAMESPACE, "
                               "OWNER_PRINCIPAL, OWNER_KEY), this gate's key (GATE_KEY_MISMATCH) and the broker key of render.broker (BROKER_MISMATCH). A "
                               "verified envelope is kept in canonical form at STATE/render-gate/envelopes/HEX/envelope.json beside its empty journal and held chain "
                               "(an audit line render-envelope-add). list shows each kept envelope, verified again, with its generator, expiry and state; "
                               "show ENVELOPE its terms (caps, bounds, hosts, window, credential, estimate), its state (the head, whether the envelope is "
                               "stopped, a stop of the gate not yet acknowledged, a catch-up) and each attempt its journal holds with its latest verified "
                               "receipt. Every use of a kept envelope verifies it again against the current answers."),
                         examples=["qargi render envelope add envelope.json", "qargi render envelope list", "qargi render envelope show renv-0001"]),
        "launch": verb("Render one item of a spec: build its request through the medium, check it, sign, journal and send it, and verify the receipts (the lead's)",
                       [("ENVELOPE", "none")],
                       [opt("--medium", "the medium whose render section maps the item to the request (an approved medium of the library)", "NAME"),
                        opt("--spec", "the spec file (read once by descriptor, no link in its path); it must pass the medium's schema and every built-in check that gates", "FILE", "file"),
                        opt("--item", "the item of the spec to render, counted from 1 (the entry of the medium's render.items: page N of a storybook)", "N"),
                        opt("--generator", "the generator pack the envelope names (an approved pack of the library, with the broker rules generator-rules/1)", "PACK"),
                        RENDER_PROJECT],
                       desc=("The request body is built from the item through the medium's render.request (a spec field within egress.allowed, or a const) and "
                             "checked against the generator's typed request fields (closed: BODY_FIELD_NOT_ALLOWED, BODY_INVALID), then against the envelope "
                             "as the broker would, in its order, so that no launch the broker refuses with a stop is sent: the pack and its skill-manifest/1 "
                             "digest (PACK_MISMATCH), the model (MODEL_NOT_ALLOWED), the operation, the endpoint (an https origin that is a submit and a poll "
                             "host of the envelope and a host of the pack, the pack's submit path: HOST_NOT_ALLOWED), the bounds (BOUND_IMAGES, BOUND_SIZE, "
                             "BOUND_REFERENCES, BOUND_FORMAT), the unit, the per-call cap (CAP_PER_CALL) and the window (ENVELOPE_EXPIRED), and the medium's "
                             "generator_needs (MEDIUM_BOUNDS) and the media types it renders (MEDIUM_MEDIA_TYPE: the type the generator gives the format is one of produce.output_media_types). The declared units are the worst case the pack's derivation gives (per-image-tier/1: each "
                             "image counts ceil(width x height / tier pixels)). The launch binds the medium {name, its skill-manifest/1 digest, the spec's "
                             "sha256}; its intent is the same for the same item of the same spec under the same medium and generator, its attempt is new. "
                             "It is signed, journaled (fsynced and committed) and only then sent; each receipt of the answer is verified before anything is "
                             "printed, and the next line names the fetch of each output. A refusal here sends nothing (exit 1); a broker that cannot be "
                             "reached leaves the launch journaled (exit 75: qargi render retransmit sends it again); a signed refusal of the broker (a cap "
                             "reached) exits 1; a failed check is an owner alert (exit 4). An audit line render-launch records each launch."),
                       examples=["qargi render launch renv-0001 --medium storybook --spec book.json --item 1 --generator flux-3-1"]),
        "status": verb("Ask the broker for an attempt's receipts and verify them, or show the gate's own state of an envelope (the lead's)",
                       [("ENVELOPE", "none"), ("ATTEMPT", "none", True)], [RENDER_PROJECT],
                       desc=("With ATTEMPT it sends render-status/1 from the held head and prints the verified receipts (a later one is caught up from the "
                             "history; a fork is an owner alert). Without it, it prints the gate's state of the envelope (its head, whether it is stopped, a "
                             "stop of the gate not yet acknowledged, a catch-up) and, when a catch-up is pending, reads the broker's history to fill it. "
                             "Exit 0, 1 for an unsigned error of the broker, 4 an owner alert, 75 when the broker cannot be reached or a catch-up waits."),
                       examples=["qargi render status renv-0001", "qargi render status renv-0001 att-0123456789abcdef"]),
        "fetch": verb("Fetch an output, released only once its bytes match the signed receipt, into the artifact store, and write its pointer (the lead's)",
                      [("ENVELOPE", "none"), ("ATTEMPT", "none"), ("SLOT", "none")],
                      [opt("--to", "the directory the pointer and the production record are written into (an existing directory, not a link)", "DIR", "dir"),
                       RENDER_PROJECT],
                      desc=("Asks for SLOT of ATTEMPT only when a verified receipt publishes it (else OUTPUT_UNKNOWN), and the gate releases the bytes only "
                            "when their base64 has the length the signed size gives and they hash to the signed digest (else OUTPUT_MISMATCH, an owner "
                            "alert). The bytes are then imported into the artifact store as qargi artifact import does (they must parse as their media type), "
                            "and two files are written into DIR, never over another file (one that holds the same bytes is left as it is): "
                            "SLOT.EXT.production.json, the production record (kind qargi-render-production: the envelope, the attempt, its intent, the launch "
                            "digest, the receipt's sequence and digest, the slot, the output's sha256, size and media type, the generator pack and model and "
                            "the medium with the spec's sha256), and SLOT.EXT.pointer.json, the pointer (kind qargi-artifact-pointer) whose path is the "
                            "item's place relative to the repository that holds DIR and whose production_record_sha256 is the record's sha256. Commit both: "
                            "the image stays in the store. An audit line render-fetch records it."),
                      examples=["qargi render fetch renv-0001 att-0123456789abcdef SLOT --to images"]),
        "retransmit": verb("Send a journaled launch again, byte for byte, after the broker could not be reached (the lead's)",
                           [("ENVELOPE", "none"), ("ATTEMPT", "none")], [RENDER_PROJECT],
                           desc=("The launch is the exact signed record the journal holds (ATTEMPT_UNKNOWN when it holds none), refused while the gate has a "
                                 "stop the broker has not acknowledged (LAUNCH_REFUSED), a catch-up pending (CATCH_UP_REQUIRED) or the envelope stopped "
                                 "(ENVELOPE_STOPPED). The broker answers a launch it has seen with its stored receipt. Exit as for launch."),
                           examples=["qargi render retransmit renv-0001 att-0123456789abcdef"]),
        "stop": verb("Stop an envelope: send the gate's stops the broker has not acknowledged, or raise one (the lead's)",
                     [("ENVELOPE", "none")], [RENDER_PROJECT],
                     desc=("When the gate holds a stop it raised that the broker has not acknowledged (after an owner alert whose stop could not be delivered), "
                           "it sends each again, the exact record it journaled. Otherwise, unless the latest verified receipt has the envelope stopped already, "
                           "it raises a stop of its own, render-stop/1 with the code OWNER_REQUESTED at the held head, journals it (no launch is sent under "
                           "the envelope from then on) and sends it; the broker answers with a stop receipt QARGI_STOP, which the gate verifies. Only the "
                           "owner lifts a stop, with a reconciliation the broker takes. Exit 0 when the broker acknowledged every stop, 1 when one is not "
                           "acknowledged yet, 75 when it cannot be reached, 4 an owner alert. An audit line render-stop records a stop raised."),
                     examples=["qargi render stop renv-0001"]),
    },
}

# The coordinator label (QARGI_ACTOR): a session that carries a valid one is of coordinator class. It may run the verbs listed here and no other: a
# verb that is not listed is the lead's, and so is every verb added later until it is listed (tests/test_gates.py, ActorVerbTable, checks that each name here is a
# verb, and lists what is allowed). The label is attribution, not an identity: it grants nothing, it only narrows (lib/help.py actor_gate decides, once, in
# the dispatcher's preamble, before any verb changes anything).
#   ACTOR_VERBS     (area, verb) -> what the verb names that the label narrows: "" nothing, "run" a run directory (its registry base must be
#                   feature/<the label's feature>), "feature" a feature name (it must be the label's feature), "base" the --base option
#                   (it must be feature/<the label's feature>). An area with no verbs (doctor, status) has the verb "".
#   ACTOR_OPTS      (area, verb) -> options that make an allowed verb the lead's (a verb that acts beyond one run, or removes without a check)
#   ACTOR_ANY_OPTS  options no coordinator's command line may carry, on any verb: --approved (a go-ahead is the lead's), --push (a push is the lead's)
ACTOR_VERBS = {}
for _area, _names, _words in (
    # only read
    ("project", "", "template show list validate profile"), ("agent", "", "list models for"), ("role", "", "list show prompt card check"),
    ("feature", "", "list"), ("marshal", "", "status check handoff"), ("upstream", "", "status review"), ("campaign", "", "show check log"),
    ("backlog", "", "graph list"), ("flow", "", "plan"), ("history", "", ""), ("suite", "", "status"), ("release", "", "plan status"), ("doctor", "", ""), ("env", "", "show check"),
    ("instances", "", "list show"), ("skill", "", "list show effective check lint"), ("tool", "", "list show effective check lint"), ("packs", "", "check outdated manifest"), ("medium", "", "list show check lint"),
    ("capability", "", "list show"),
    ("owner", "", "signers"),    # only with the subcommands of ACTOR_SUBVERBS (status reads the signers file, writes nothing and asks for no key)
    ("artifact", "", "check"),
    ("generator", "", "list show lint"),
    ("status", "", ""), ("report", "", ""), ("watch", "", ""), ("methodology", "", "list show check files deployment"),
    ("cloud", "", "list show check"), ("provider", "", "list show check addenda notes model"), ("noticed", "", "list"),
    ("team", "", "brief check contract"), ("memory", "", "lint get tiers check"), ("canon", "", "check plan audit"),
    ("credential", "", "check"), ("discover", "", "sources search recommend show"), ("lead", "", "usage compact-check status"),
    ("supervise", "", "status hooks"), ("local", "", "list"), ("plan", "", "show"),
    # a coordinator's own work, narrowed to its feature
    ("local", "base", "prepare"), ("local", "run", "run verify clean"), ("review", "run", "check"), ("feature", "feature", "status verify"),
):
    for _verb in (_words.split() or [""]):
        ACTOR_VERBS[(_area, _verb)] = _names
# ACTOR_SUBVERBS  (area, verb) of ACTOR_VERBS whose script dispatches on the word after the verb -> the subcommands a coordinator may run. The first word
#                 after the verb must be one of them, else the command line is refused as an unlisted verb is: a subcommand added to such a verb later is
#                 the lead's until it is listed here (tests/test_gates.py, ActorSubverbTable, reads each one from the verb's dispatch, and checks that every
#                 allowed verb whose first argument is a subcommand or a fixed word is a key here). No word after the verb is let through: the script prints its usage.
#                 Every other row of ACTOR_VERBS takes no subcommand: its first word is a name or a value (a project, role, run, feature, version, id, file,
#                 topic, query), not a word its script dispatches on, or it takes no word at all.
ACTOR_SUBVERBS = {
    ("owner", "signers"): ("status",),                  # lib/owner_sig.py main: status only reads the signers file
    ("project", "profile"): ("check",),                 # lib/project.sh profile: check only reads the profile
    ("backlog", "graph"): ("check", "show", "why"),     # lib/backlog_graph.py main: all three read the graph and the backlog and write nothing
    ("flow", "plan"): ("check",),                       # lib/run_plan.py main: check only reads the plan file
}
ACTOR_OPTS = {
    ("local", "clean"): ("--discard", "--applied", "--legacy", "--stale", "--orphans", "--yes"),   # only clean RUN: the other forms reach runs of other features
    ("marshal", "handoff"): ("--write",),                                                # a coordinator does not change who leads
    ("release", "plan"): ("--again",),                                                   # it discards a recorded cut
    ("discover", "search"): ("--online",),                                               # it fetches from outside hosts (the research grant is the lead's)
    ("discover", "show"): ("--online",),
    ("packs", "outdated"): ("--online",),                                                # it asks each origin for its ref (the lead's, audited)
    ("packs", "check"): ("--archive-unmanaged",),                                        # its plan and apply move files out of a checkout
}
# ACTOR_WORDS     (area, verb) of a verb whose first word may be a name, an option or an action -> the actions of it that are the lead's (the form of a reader that writes)
ACTOR_WORDS = {("history", ""): ("repair",)}
ACTOR_ANY_OPTS = ("--approved", "--push")

TOPICS = {
    "coordinator": ("The coordinator label", [
        "A lead may let a coordinator session run the dispatch work of one feature (prepare, run, verify, clean) while the lead keeps every gated act. The session says so with the "
        "environment variable QARGI_ACTOR, a label of the form <lead-id>:coord:<feature>:<n>: a lead identity of the form the marshal accepts (letters, digits and . _ @ : + -, never /), "
        "the word coord, a feature name, and a positive integer, at most 128 characters in all. A value that is set and not of that form is refused by every verb (exit 2, the form shown): "
        "it never counts as no label (help, version, completion, the guard and the run-event hooks are let through: they change nothing and must not fail). Unset or empty is no label, and nothing changes.",
        "The label narrows and grants nothing. A session that carries it runs as coordinator class: it may read, and it may run the verbs listed below, and every other verb is refused "
        "before it changes anything (exit 2, \"a coordinator does not ...; the lead runs it\"): feature start, sync, merge, park and finish; every release verb but plan and status; "
        "branch prune; every verb or option that pushes; any command line with --approved; marshal claim, set, renew, release, take, takeover, finish, enable, disable, key, signers, "
        "resign and forget, and handoff --write; upgrade, install, export and import; the verbs of project, provider, packs, skill, tool, memory, canon, agent, instances, "
        "cloud and env that change stored configuration; local close, report, clean --discard, --applied, --stale and --orphans; review save and apply; discover search and show and packs outdated with --online, which reach outside hosts; packs check with --archive-unmanaged, which plans and makes a move of files out of a checkout; "
        "packs load, which writes the verified copies of the packs in the state.",
        "Allowed: the verbs that only read, local prepare, run, verify and clean RUN, local list, review check, feature status and verify, marshal check and status, role card, backlog list and graph, flow plan, history, suite status, plan show, "
        "lead usage, provider notes, owner signers status and doctor. Of a verb that takes a subcommand only the listed subcommands are allowed: owner signers status, "
        "project profile check, backlog graph check, show and why, and flow plan check; any other subcommand is refused as an unlisted verb is, and so is one added later "
        "until it is listed. It is narrowed by feature: local prepare needs --base feature/<the label's feature>; a local or review verb that names a run is "
        "refused when the run's base is another feature; a feature verb that names a feature is refused for another one. A coordinator may clean any run of its own feature, "
        "also one a stopped predecessor prepared (the narrowing is by feature, not by label). Where a verb that is narrowed by feature or run is given an option it does not declare, "
        "it is refused (exit 2): the verb may read the words after such an option differently than the narrowing does, so what it names could not be told. "
        "The narrowing is checked where the target is resolved: the gate in front of the verb refuses early, and the script then checks the run, the feature or the base it is about "
        "to act on, once it has read its own command line (local prepare, run, verify and clean, review check, feature status and verify), before it changes anything or renews a lease. "
        "That check is the one that counts: a run word that starts with a dash (a link named --again in the working directory) is refused, and so is a path that reaches another "
        "feature's run by a link before a .., or an output that is a run of another feature.",
        "Some of the allowed verbs write something small, and are allowed for that: qargi credential check appends a line to the audit log and asks the remote with a push "
        "--dry-run that sends nothing; qargi review check renews the lead's lease of the feature the run belongs to; the verbs that fetch (marshal status and check, unless --no-fetch) "
        "update what this machine holds of the remote. None of them changes a branch, a run or a record of who leads.",
        "qargi local prepare under a label records the label and the feature with the run, in the lead's registry. qargi local list --actor ID (the whole label, or a prefix ending at "
        "a colon: a lead identity may hold colons, so a prefix such as lead-1: also matches the labels of a lead whose identity begins with it; give the whole label when that matters) "
        "and --feature NAME list the runs by them; qargi local verify --mine verifies every open run recorded under this session's label.",
        "The label is attribution, not an identity and not an authority: it is unauthenticated, a session can unset the variable, and it is never compared as an identity for a lease, an "
        "approval or a marshal record (QARGI_LEAD stays the lead identity). It stops a coordinator that follows its brief from doing a lead's act by mistake; it does not stop a hostile session. "
        "A member's guard is unchanged by it: a member that sets the variable can only narrow itself."]),
    "concepts": ("The model in one page", [
        "Task: you describe one task and an executable check that decides it is done. An agent works on it in its own clone and hands back "
        "numbered patches, one per commit, with a manifest. Members are instructed to return patches without pushing; lead grants are described in qargi help push.",
        "Roles are build, write, review, test and lead: build changes code, write writes the operational docs, review judges a change and changes no file, test writes and runs tests, lead coordinates a team. Each role is defined by its role text, which comes with the task block. The local workers are members you name and give roles (qargi agent add NAME --roles build,test); qargi agent for ROLE prints the member that serves it. "
        "A role has its own model, effort, skills and packages, stored in the project's answers.",
        "Local or cloud: local (a member on this machine) is the default. The cloud is used only when your request for that task names it, "
        "and start and send require and log your words with --asked. Other commands describe their gates in their own help.",
        "You decide: the coordinator re-verifies everything an agent returns (qargi review check), applies it as separate commits, and "
        "requests approval for pushes outside an existing scoped lead grant. Long-lived branch finishing and release commands retain their plan gates."]),
    "roles": ("Roles and members", [
        "Role build: changes the code with its tests, manual page, help and changelog.",
        "Role write: writes the operational documentation on its own branch.",
        "Role review: reads a change, runs its checks and reports a verdict, and changes no file.",
        "Role test: writes and repairs tests and proves them failing first and stable.",
        "Role lead: it does no work of its own; it coordinates a team of members on one task (qargi team, the skill qargi-team).",
        "A member is a local agent you name (qargi agent add forge --roles build,test), rendered from the one member definition "
        "qargi ships. The task block names the role and carries its role text; there is no role skill to load. qargi agent for ROLE prints the member "
        "dispatch spawns. A cloud agent serves one role, is named <project>-<role> and carries its role text in its prompt.",
        ]),
    "approvals": ("Plans, tokens and your go-ahead", [
        "A command that requires a plan token prints a plan first. The plan ends with a plan token, a hash of what would be done.",
        "qargi report approvals counts, from the audit log, how often each verb had your words, repeated ones or none.",
        "To apply, run the same command with --plan TOKEN, and with --approved \"your words\" where the verb asks for them (below: which do). If the plan changed in between, the token no longer "
        "matches and nothing happens.",
        "Add --json to any verb to get the plan as one JSON object instead of text: {verb, plan, token, apply, exit}, where apply is the command "
        "line to run once the person has agreed (the call as given, without --json, plus --plan TOKEN, and --approved with a placeholder for the person's own words where the verb asks for them). "
        "The token is never searched for in the text: skill|tool import, seal and update write it to a structured result (--plan-out, in a private directory "
        "--json makes, or the FILE the call gives), read only when the call succeeded and wrote it then, and any other verb gives one only when its last line is the token line in full. "
        "A verb that gave no token (it ran, or refused, or printed the token elsewhere) gives {verb, plan: null, token: null, output, exit}; the exit status is the verb's and its error "
        "messages stay on stderr. --json never supplies --plan or --approved, and a call that carries them runs as it would without --json, wrapped the same way "
        "with a null token. A verb that describes a --json option of its own keeps it.",
        "A plan that a verb printed is kept so that it can be shown again: qargi plan show TOKEN (--json for the record) prints the verb, what it acts on and the labelled lines that were hashed, "
        "with the values in clear and a kind for each (ref, path, name, sha, label or count), from STATE/plans/TOKEN.json (mode 600, seven days, nothing in a dry run). It changes nothing and works in a dry run. "
        "The plans of the verbs docs/reference/plan-record.md lists keep it (plain lines or one line of words; packs seed, provider enable and disable, local clean --orphans and the link verbs keep none yet); a token of a plan that keeps none is not known to it (plan-unknown), and a plan whose record could not be kept still prints its token. The record is a draft, schema qargi.plan/0, and "
        "the token stays the first 12 hex digits of its input_sha256: a record whose lines (or input_newline) were edited no longer hashes to its token and is not shown (plan-record-invalid), and one past its seven days is not shown either (plan-expired). The hash binds the lines only: the verb, the target, the context, the labels, the kinds and the times are not under it. They are checked for their form, and expires must be created plus seven days, but a hand edit that keeps them well formed (another verb, say) is shown as it stands: the file belongs to the owner, and the record is a reading aid, not a signature; "
        "applying a plan does not check its age.",
        "start and send require --asked \"your request\" naming the cloud instance. The gate records it in the state directory's "
        "append-only audit log. Consult each command's help for its request and approval requirements. "
        "Audit entries record supplied --asked and --approved words only where the command calls audit_log.",
        "qargi lead grant and revoke are interactive instead: you confirm each step at the terminal, and that is the approval.",
        "The rules. The token covers the plan the person saw, and an apply refuses when the plan is no longer that one. The --approved text is "
        "recorded, not verified: it is not proof that a person agreed. Never allow-list a gated verb in the runtime's settings: the permission "
        "prompt is the person's real control. A member never applies: it reports the plan and its token, and the lead shows them to the person "
        "(what the member's guard refuses: qargi help guard).",
        "Words in the chat cover the acts they name, in this session. Nothing said passes a failed or missing check: that is something to get, not to ask for."]
        + _APPROVALS.topic(_APPROVALS.load())),
    "guard": ("What a member's guard refuses", [
        "These best-effort checks apply where the adapter installs qargi __guard (qargi provider show RUNTIME). Members run as your OS user; local verify compares snapshots.",
        "It refuses skill and tool new, import, seal, remove, unlink, link, enable, disable, accept and unaccept; "
        "discover install; import; packs apply, seed, link, unlink, member-skills, render and load; project set (models, release, test_command, gates, env, site, backlog, packs, runs, upstream, git, review, repo.long_lived, roles, lead.push, branches.push_features, branches.push_develop, branches.develop_deploys), init, new, remove, link and unlink; "
        "provider new, import, seal, remove, enable, disable, attest, accept, check and adapter-run (the rest "
        "read); release publish, sign, sign-tag, site, assets and fix; grant verbs but list, show; credential setup; lead grant and revoke; marshal claim, set, renew, release, take, "
        "takeover, finish, enable, disable, key, signers and resign (handoff only with --write); feature start, finish, verify and park; branch prune; changelog renumber without --check; "
        "upstream status, sync; backlog done; prefs; ref record; memory init, "
        "move, split, merge and copy; cloud set, unset and login; upgrade; local run, prepare, verify, close, reassign and clean; agent remove; review apply, done, merge, save and widen; env plan and apply; team run and task; --grant (any verb).",
        "A member reaches only its run (member-run-owner).",
        "It refuses writes in the pack library, credentials, the install record, the runtime's skills, agents and plugin directories, the installed copy, "
        "the state's render, providers, marshal, grants, feature and saved-run directories, its ref journal, the memory tiers, ~/.config/anthropic, and the "
        "lead's git configuration, session and shell setup files. "
        "It refuses install.sh and lib/install_record.py (its engine) in any use. "
        "The install record is install.json, install.d and install.lock. "
        "Reading stays allowed except the lead's signing key and credentials/grantee_*. It refuses git push, send-email, imap-send, p4 submit, daemon, remote changes, -c or config of keys that run programs (alias.*, core.worktree), exporting GIT_DIR, rsync to a host.",
        "A command is cut at every ; && || | and newline, inside quotes and heredocs, and a substitution is a command. A piece that starts with git push, git tag NAME, ssh, scp, sftp or gh "
        "is refused even in text (not mid-sentence); any other refused verb is text when every command is echo, cat, tee, grep, egrep, fgrep or git commit|log|status|diff|show|add (head, tail, wc, true and false may stand beside them; "
        "with a lead verb so may cd, pushd, popd, printf without -v, unless git does) "
        "and the line has no comment, substitution or backslash that could move a quote or a separator (none beside a heredoc), "
        "as is a heredoc body cat or tee gets, bar lines starting qargi, and a commit message in a quoted heredoc that is the whole -m word (only recognized literal git commit options before it). "
        "Piped shell programs and here-strings are read; curl | sh, bash < f and unreadable constructs (case, coproc, functions, backslash-newline) are refused. A cd it cannot read refuses relative writes.",
        "Wrapper options (sudo, env, timeout...) are read from a table; except for the read-only class's writes, an unknown one is judged with and without the next word. "
        "bash's one-dash long options and source -p DIR NAME are read. A value the shell builds ($(, ${ or a backtick; not a plain $NAME) makes a shell's or python's options unreadable: any lead-only script the command names is refused.",
        "The read-only class (review) may write only OUT and TMP. It runs build, vet and test commands as given; assigning PATH, GIT_* or any other name that picks a program or options is refused, not the command; never assign TMPDIR (command dispatch sets it to the run's TMP; in-session, check the inherited TMPDIR before a test that writes).",
        "Setting QARGI_NESTED (skips a plan token), or changing QARGI_LEAD or QARGI_INSTANCE, is refused.",
        "A refusal is a result: report it."]),
    "refusal": ("A refusal's code and the rule behind it", [
        "A command that a rule stops prints, on standard error, a line that starts qargi-refusal/1 and holds one JSON object (the code, the exit status, the verb, the project, the role and, in detail, qargi's own text: "
        "the typed fields as key=value, with dry=1 first in a dry run), then 'qargi: refused [CODE] message', a 'why:' line and a 'next:' line. The code names the rule once, in the catalogue lib/refusals.json. "
        "qargi help refusal lists the codes; qargi help refusal CODE prints the entry of one (an unknown code exits 2): the rule, why it exists, its class and exit status, its status, "
        "the fields its message fills, the message, and the next step for a lead and for the owner's own session.",
        "The object of the line is a document of the kind qargi-refusal (qargi help json qargi-refusal): it carries schema and kind beside the code, and the number after qargi-refusal/ is its schema. "
        "The exit status of the process is the exit of the code, and it is one of four: 1 (a refusal), 2 (a guard's deny, or a verb that does not apply to the project or a removal that something holds back), "
        "3 (a refusal that a retry may cure: the remote of the shared records could not be asked, class marshal-remote, or the relay could not ask the remote of a managed lead's push request, class seat-push) and 77 (a refusal of the lead seat). A refusal of a verb that prints a JSON document leaves standard output empty.",
        "A code is live when a verb raises it, planned when it is written down before a verb raises it (so that it is reviewed early) and withdrawn when it is no longer raised; a code is never reused. "
        "The guard's refusals carry the code in front of their sentence. A note, 'qargi: note [CODE] ...', names a rule that will apply later and changes no exit status. "
        "docs/reference/refusals.md is the page of the catalogue, generated from it."]),
    "json": ("The JSON documents qargi prints for a program to read", [
        "A document that this tool prints for a program to read is one JSON object that names itself with two fields: kind, a string of the form qargi-NAME, and schema, an integer of 1 or more that belongs to the kind. "
        "A reader checks the kind, then the schema, stops on a kind or a schema it does not know, ignores a field it does not know and never parses a text field (detail, note, a warning). "
        "The integer of a kind rises when a field is removed, renamed, retyped or changes its meaning, and stays when a field is only added; a number in a document is a whole number within 2^53 - 1. "
        "Exit status 0 means one complete document on standard output. A rule that stops the verb prints a qargi-refusal line on standard error and no document, and exits 1, 2, 3 (a refusal that a retry may cure) or 77 (a refusal of the lead seat).",
        "qargi help json lists the kinds; qargi help json KIND prints the fields of one kind (an unknown kind exits 2); qargi help json KIND --json prints the registry file of the kind itself. "
        "The pinned kinds are qargi-marshal-status, qargi-marshal-check, qargi-handoff and qargi-refusal; every other --json output is unpinned and may change. "
        "docs/reference/json-output.md holds the rule, the table of kinds with what each verb writes, and how to qualify a reader with tests/fixtures/json/."]),
    "naming": ("How resources are named", [
        "Project and role are single lower-case tokens. An instance is <project>-<role>, for example acme-build. A session is "
        "<instance>-<task-slug>, and the agent's branch is agent/<task-slug>.",
        "Cloud resources follow <project>-<component>[-<role>]: the agent <project>-<role> (acme-build), the deployment "
        "<project>-deployment-<role>, the shared <project>-environment, and the stores <project>-memory and <project>-reference. "
        "The lead is <project>-lead, and so is its agent.",
        "qargi instances normalize renames existing resources to match."]),
    "memory-stores": ("The two memory stores", [
        "<project>-memory is where agents write verified how-to facts they learn, under their own role folder (shared/ is curated and reached by promotion). <project>-reference is read-only: rules, workflow and "
        "conventions you and the coordinator curate. Both have shared/ for every role and roles/<role>/ for one.",
        "An agent reads each store's README.md, then shared/INDEX.md and its role's index, then only the notes its task needs. "
        "The canon (qargi canon) fixes the layout and the note format. Read one note with qargi memory get.",
        "qargi memory split, merge and copy move notes between two stores (directories, .jsonl dumps or store ids). Nothing is deleted: "
        "what leaves a store is archived under /_archive/<date>/, a collision goes to /_conflicts/<date>/, and the origin of every "
        "note written is added to its Sources: line."]),
    "push": ("Who may push", [
        "Push policy reserves pushing to the lead. Without a scoped grant, ask before each push. Plan-gated flow commands retain their own approval requirements.",
        "The stored lead.push.local grant lets the session leading push the branches of lead.push.branch_pattern (agent/*) and open pull requests without asking each time. Enforcement depends on the selected runtime and its tool permissions; inspect that adapter before relying on it.",
        "The cloud lead grant, lead.push.cloud = branches, supplies a GitHub tool with a fixed allowlist. It asks before merging when lead.push.merge is ask, and omits that tool when it is never. Set it up with qargi lead grant. Long-lived branch finishing and release/publication commands retain their command-specific approval gates.",
        "The branch pattern is no barrier: it reaches a lead as an instruction, and only branch protection on origin enforces it. The cloud lead's token can write to every branch "
        "that origin does not protect.",
        "The scoped cloud GitHub tool excludes release creation. Release publication remains a lead operation under the release gates.",
        "A push answer (lead.push.local, cloud, branch_pattern, merge and release; branches.push_features, push_develop and develop_deploys) gets wider only with a plan token and the owner's words "
        "(qargi help project set): a narrowing is plain, a member changes none of them, an answers file of project init, new or attach never widens them, and qargi import and "
        "lead state import keep this seat's. A new project gets its grant after it is stored. qargi lead status shows them, and what the audit log holds of the grant stored: a record to read, never an approval.",
        "This guards against slips, not against a lead who goes around it. Not held are a hand edit of the answers file, a git push by hand, other answers "
        "through QARGI_CONF or QARGI_HOME, words that are relayed or made up (they are recorded, and whose they are cannot be told), and words fed to qargi lead grant "
        "through QARGI_TTY_IN in place of the terminal."]),
    "environment": ("Declaring a development environment", [
        "There is no file format of this tool for it. A project says how to set up a checkout in what it already has: a section of AGENTS.md (or README.md) headed "
        "Development environment, Environment or Setup; version pins in go.mod, .tool-versions, mise.toml, .python-version, .nvmrc or package.json; "
        ".gitmodules; and two targets of its task runner (Makefile, justfile, Taskfile.yml or mise.toml tasks): bootstrap, which installs "
        "everything idempotently, and doctor, which prints one line per item and exits non-zero on a missing one. setup and check are accepted names.",
        "Anyone, with or without qargi, runs the dry run (make -n bootstrap), reads it, runs bootstrap, then doctor. qargi env show prints what it "
        "found and the commands it would use; it runs nothing. qargi env check runs the doctor (the project's code, as trusted as test_command), "
        "adds the project's links, members, packs and memory and ends with ENV OK or ENV INCOMPLETE: N missing (...). A doctor line that "
        "begins with missing, fail or error, or ends with missing or not found, is a missing item; one that begins with expected is not red. "
        "qargi env plan runs the dry run (a dry run still runs project code: make -n expands $(shell ...)) "
        "and shows it with a plan token; qargi env apply runs bootstrap once for that plan. Both are the lead's.",
        "A tool a role needs that the bootstrap does not provide (a pinned linter from go install, a downloaded binary, a vendored test framework "
        "that is a submodule) is declared once in the project's answers, roles.ROLE.tools (qargi help project set): env plan shows each with its state, "
        "env apply installs the go tools and binaries (the binary's sha256 must match), env check reports one that is missing or wrong, and "
        "qargi local prepare checks the submodules out in every member clone from the lead's copy, offline. Plain apt packages stay in roles.ROLE.apt.",
        "For the author of a doctor target: print one line per item, for example the tool and its version. Start a line with missing, fail or error "
        "when the item is absent or wrong (such a line is a missing item); start it with expected for a known failure that is accepted (shown, not red); "
        "any other line is information. Exit non-zero when anything is missing, and change nothing.",
        "qargi project new writes an AGENTS.md section and stub bootstrap and doctor targets (the doctor fails until you fill it in); project attach "
        "lists what a repository lacks; project adopt drafts the missing files on a branch to review. qargi provision plan prints the bootstrap command as "
        "setup-script text, and marshal handoff gives the last check and apply.",
        "The project's answers can replace a command and list accepted failures: env.doctor_command, env.bootstrap_command, env.dry_run_command "
        "and env.known_failures (qargi project set acme env.known_failures '[\"line\"]'). They are overrides, never a second description."]),
    "files": ("Where things are", [
        "Configuration: ~/.qargi/config: projects/, instances.json, profiles/, packs/, credentials/, install.json, install.d/, install.lock.",
        "State: ~/.qargi/state: sessions.json, local-runs.jsonl, audit.log, runs/, backups/, provision/.",
        "Overrides: QARGI_HOME replaces ~/.qargi; QARGI_CONF and QARGI_STATE replace the two directories and win over it. XDG_CONFIG_HOME and XDG_STATE_HOME are not used. "
        "QARGI_PROJECT names the project when you are not inside its repository. QARGI_ROLES replaces the list of roles. "
        "QARGI_DRY_RUN prints a session request with secrets masked instead of sending it.",
        "These are user-installation defaults. In dev mode, configuration and state can live in checkout-local .qargi (qargi help dev). Project repo-tier memory can be committed, and shared marshal records can be commits on the project remote."]),
    "dev": ("Running a branch checkout", [
        "install.sh --user records the tool it installed in ~/.qargi/config/install.json (with whether it is linked or copied). A checkout run from any other place (its own bin/qargi, "
        "for example in a worktree) is then a dev run: it keeps its configuration and state in <checkout>/.qargi (ignored by version control), prints "
        "'qargi: dev run from ...' on stderr once per command, and never touches your live data. Without install.json every checkout is the installed one.",
        "QARGI_HOME, QARGI_CONF or QARGI_STATE, when set, win: QARGI_HOME=~/.qargi makes a dev run use live data on purpose.",
        "help, version, completion, the guard and the run-event hooks print no banner. Hook-enabled runtimes call qargi __guard from PATH, which normally resolves to the installed "
        "copy; put <checkout>/bin first on PATH to test the guard or the hooks of a branch."]),
}

# A topic may have subtopics (qargi help TOPIC SUBTOPIC): text that is read on its own and kept out of the topic so that this stays short. TOPIC: {SUBTOPIC: (title, [paragraphs])}.
SUBTOPICS = {
    "guard": {
        "barriers": ("Which barrier holds on each runtime, and the places the guard protects", [
        "A guard hook, where the adapter installs qargi __guard, checks the calls listed under guard. Verbs changing the pack library, links, renders or checkouts, and verbs given --online, "
        "refuse a member's run themselves, on every runtime, before any plan, request or write with member-lead-verb (exit 2). QARGI_NESTED cannot replace a token. "
        "A sandbox holds a member of a runtime that has no hook when local dispatch reports SANDBOX=strong. Codex shell commands have no network, though the client does. "
        "In-session shell calls use the CARD envelope with qargi __box for per-call isolation. Host file tools rely on path checks. See docs/members-and-providers/member-sandbox.md for write exceptions.",
        "Where only managed hooks run, such a hook passes each member call to qargi __guard --managed [--provider NAME] (docs/members-and-providers/README.md; qargi doctor: managed-hooks).",
        "Of capabilities, research and pack origins it refuses capability need, interpret, decide, brief, close and supersede (list and show read); research and discover research; skill and tool update, also with --set-origin; "
        "packs check with --archive-unmanaged; and any verb given --online, also abbreviated or with a value (discover search, discover show and packs outdated are open without it, but not with a word the guard "
        "cannot read or through xargs). Run by name it refuses lib/capability.py (but for list and show), research.py, research_fetch.py, packs_origin.py, packs_txn.py, packs_run_draft.py, checkout_exclude.py, refusal.py basis store|scratch (STATE/plans) and "
        "packs_audit.py archive-plan and archive-apply. skill lint, tool lint, capability list and show, packs outdated without --online and packs_audit.py inventory stay open.",
        "It refuses writes in CONF/packs/.txn and .lock, STATE/capabilities, STATE/research (cache, reports, fetch log, quotes), STATE/packs (origin check, verified copies), "
        "STATE/backups/checkout and STATE/plans. A member is never handed research quote text: a read of STATE/research/quotes, reports or cache (the Read tool, Grep, a command that names a file there, or a search that starts at or above "
        "those directories) is refused as a read of the signing key is; ls, stat, test and cd stay allowed, and so does research/fetch.log. Ask the lead for signals, flags and counts, never for the text."]),
    },
}

ENVIRONMENT = [
    ("QARGI_HOME", "the directory that holds config/ and state/ (default ~/.qargi; a dev run: <checkout>/.qargi, see qargi help dev)"),
    ("QARGI_CONF", "the configuration directory (default $QARGI_HOME/config); wins over QARGI_HOME"),
    ("QARGI_STATE", "the state directory (default $QARGI_HOME/state); wins over QARGI_HOME"),
    ("QARGI_RUNS_ROOT", "a directory to scan for local run directories (qargi.*) in qargi report, besides the registry"),
    ("QARGI_PROJECT", "the project to use when the current directory is not inside its repository"),
    ("QARGI_ROLES", "the list of work roles (default: build review write test)"),
    ("QARGI_INSTANCE", "an instance id that replaces only the id the marshal reads from this qargi state's instance file (1 to 128 characters of A-Z a-z 0-9 . _ @ : + -; never written; a member run cannot set or unset it); the file still decides moved detection, the work tree key and the signing principal"),
    ("QARGI_DRY", "set to 1 by --dry-run inside the verb that has it (release start, push and fix --push, feature finish, branch prune): a helper that writes (the audit log, the state files, the journal, a ref move, a commit) "
                  "stops the verb with exit 70, and git and gh pass only commands that read; unset, empty and 0 are a normal run. Do not set it yourself"),
    ("QARGI_VERB", "the verb a refusal's contract line names, as 'feature finish' (default: the verb the script was run as); the scripts that raise a refusal set it, you need not"),
    ("QARGI_PLAN_NOW", "a time (UTC, 2026-11-22T10:00:00Z) that stands for the clock of the plan records: when a plan is kept (created, expires) and when qargi plan show asks whether it is past its seven days; for tests, you need not set it"),
    ("QARGI_ROLE", "the role a refusal's contract line names (default: none); set by a member's run, you need not"),
    ("QARGI_DRY_RUN", "print a session request, with secrets masked, instead of sending it; qargi env apply stops before it runs the bootstrap"),
    ("QARGI_ENV_TIMEOUT", "seconds the dry run of qargi env plan and apply may take (default 120)"),
    ("QARGI_HOOK_MARSHAL_SECS", "seconds the session-start hook gives the read of the open features (qargi marshal status --all --brief --no-fetch) before it leaves the block out "
                                "(default 5; a whole number from 1 to 9999, anything else is ignored); a test on a loaded machine raises it"),
    ("QARGI_ACTOR", "the label of a coordinator session, <lead-id>:coord:<feature>:<n> (qargi help coordinator): a session that carries it may run only a coordinator's verbs, on its own feature (everything else is refused, exit 2), "
                    "qargi local prepare records it with the run, local list --actor and local verify --mine use it. A value that is set and not of that form is refused by every verb with exit 2; unset or empty is no label. "
                    "It is attribution only: unauthenticated, no identity and no authority (QARGI_LEAD stays the lead identity), and a session can unset it"),
    ("QARGI_LEAD_RUNTIME", "the runtime of the lead's own session for qargi provider notes, when it is not the project's (the option --lead-runtime wins; an empty value is none)"),
    ("QARGI_BUSCTL", "the program qargi doctor asks logind with (default busctl)"),
    ("QARGI_DOCTOR_MIN_FREE", "the percent of free space under /dev/shm below which qargi doctor warns (default 10)"),
    ("QARGI_LOGINCTL", "the program qargi doctor reads the user's linger with (default loginctl)"),
    ("NO_COLOR", "turn off bold in the terminal help"),
]

FILES = [
    ("~/.qargi/config/projects/NAME.json", "the answers about a project"),
    ("~/.qargi/config/preferences/", "the owner's lasting rules: person.json and projects/NAME.json, mode 600 (qargi prefs)"),
    ("~/.qargi/config/instances.json", "the registry of instances"),
    ("~/.qargi/config/profiles/NAME.md", "a repository's gates and review rules, given to agents with a task"),
    ("~/.qargi/config/packs/", "the library of skills and tools, and their links"),
    ("~/.qargi/config/credentials/", "token files, mode 600"),
    ("~/.qargi/config/secret-scan/PROJECT.allow", "the allowlist of qargi secret-scan for a project: known test keys and pinned findings, outside the repository"),
    ("~/.qargi/config/install.json", "the tool root install.sh recorded; a checkout run from elsewhere is a dev run"),
    ("~/.qargi/config/install.d/", "the install records: one manifest per runtime, a shared one, one per project and runtime; --uninstall removes exactly what they list"),
    ("~/.qargi/config/install.lock", "held by install.sh while it reads or changes the install records"),
    ("~/.qargi/state/sessions.json", "the tracker of cloud sessions"),
    ("~/.qargi/state/audit.log", "append-only entries from commands that call audit_log, with supplied --asked and --approved words"),
    ("~/.qargi/state/runs/", "collected outputs of runs"),
    ("~/.qargi/state/plans/TOKEN.json", "the plan a verb printed under that token (mode 600, kept seven days, none in a dry run): qargi plan show TOKEN"),
]

WORKFLOW = [
    ("See it work", ["qargi try                                 # no account, no network"]),
    ("Your repository", ["qargi setup                               # in it; then with --plan and --approved"]),
    ("One task, local", ["RUN=$(qargi local prepare --repo . --base main --slug rename-verb --role build --task-file task.md --done \"make test\" | sed -n 's/^RUN=//p')",
                         "qargi local run $RUN && qargi local verify $RUN", "qargi review check $RUN/out && qargi review apply $RUN"]),
    ("A team", ["qargi team brief acme code-docs --task \"rename the verb\" --done \"make test\" --base develop",
                "qargi lead status acme", "qargi team check ./run"]),
    ("One task, cloud", ["qargi provision plan acme-build    # once; then apply it with --plan and --approved",
                         'qargi send acme-build "$BRIEF" --label rename-verb --asked "use the cloud builder"',
                         "qargi watch SID    # in the background", "qargi collect SID ./out", "qargi review check ./out"]),
]

_CORE_NAMES = {c for _, rows in CORE for c, _ in rows}
for _name, _spec in COMMANDS.items():
    _spec["area"] = "core" if _name in _CORE_NAMES else "extra"
