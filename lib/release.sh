#!/usr/bin/env bash
# shellcheck disable=SC2154,SC2034  # af, REPO, PROJ, TESTCMD come from gitflow.sh (project_load); REFUSE_MORE, CW_* and FIX_* are read by refuse and the callers of cut_why
# Releases and hotfixes, by the usual git-flow rules (long-lived master and develop, short-lived release and hotfix branches):
#   release/<version>  from develop, merged into master (tagged); that tagged master merge commit is then merged into develop; then deleted
#   hotfix/<version>   from master,  merged into master (tagged); that master merge commit is then merged into develop, or into the open release branch
# The merges are --no-ff. The commands are those the model lists, done in temporary worktrees; a branch moves only after
# every merge has succeeded, so a conflict leaves everything as it was. Between start and finish the branch is pushed
# and a pull request into master runs CI on the commit that will be released.
#
#   release.sh start VERSION [--hotfix]     branch from develop (master for a hotfix); the first commit bumps VERSION and dates
#                                           the changelog and man page. A release starts only from a develop whose head passed `verify`.
#                                           Without --plan and --approved it prints the plan (branch, base, files bumped) and a token; with them it applies
#                                           and writes a line of the audit log, and removes the bookkeeping files (STATE/conflicts/PROJECT-KIND-VERSION-into-*.master and
#                                           .done) that an earlier, given-up finish of the same version left.
#                                           Preflight: a man page's .TH date and version are set too, and a CHANGELOG.md needs
#                                           content under '## [Unreleased]' (--allow-empty-notes waives that); otherwise it refuses.
#                                           A release (not a hotfix) then lists the features merged into develop since the previous tag.
#   release.sh status VERSION [--hotfix]    the full-suite verdict names the command that produced it, when it ran, how long it took and its mode (-j N, shard I/K) (the suite record); a
#                                           release.test_command that is not that command gets a line of its own: the pass is not the release gate.
#                                           For an existing tag also warns: no GitHub release for it (gh release view, through
#                                           QARGI_GH), or its commit lacks .github/workflows/release.yml while the branch has it;
#                                           with release.sign set and no release yet it says "awaiting signature" until `sign` recorded
#                                           one that still holds, and "VERSION is ready for signing" when the repository is in the state sign needs
#                                           With a branch: the pull request's checks (gh pr checks: name and pass/fail/pending). With a tag: the
#                                           checklist after the release: tag on origin, GitHub release, the assets of release.assets, the signatures of
#                                           the signed list of the release files and its .sig, and the project's release.after_steps (steps recorded by
#                                           `finish`; `step` marks one done).
#   release.sh verify VERSION [--hotfix] [--waive-environment PARTS --plan T --approved W] [--queue-wait SECONDS]
#                                           run the whole suite on the branch head (develop's head before a release starts); same warnings. Before the suite starts
#                                           it waits its turn in the queue of the whole-suite runs (as feature verify does; --queue-wait bounds the wait: suite-queue-busy).
#                                           With the answer verify.environment the suite and each gate start through lib/suite_env.py; a part
#                                           that cannot be applied refuses the run, and the waiver is as for feature verify (per run, audited)
#                                           With the answer release.version_files (a list of paths) start, status and verify check that each file contains
#                                           VERSION at the release branch and warn of the ones that do not: "bump these on the release branch". No answer, no check.
#   release.sh fix VERSION [--hotfix] [--push [--plan T --approved W] | --record]
#                                           a worktree on the release branch under the worktree root (prints its path), to commit a fix in; --push is `push`.
#                                           --record journals the commits made there (the lead's record of fact: no plan, no token, no approval; lead only) so a run prepared
#                                           before them verifies, and with a live cut says whether they stay inside the cut's fix_paths (the paths its plan named: the fragments
#                                           directory, CHANGELOG.md, the version file and release.version_files; docs/ and the manual pages are outside). Inside: `fix` is recorded
#                                           and push goes on under the cut's approval. Outside: nothing is recorded, the notice cut-fix-outside lists the commits, and push takes its
#                                           own plan (which re-anchors the cut). `push` makes the same catch-up and the same check itself.
#   release.sh start|push|fix --push ... --dry-run
#                                           the verb as far as its refusals, changing nothing (QARGI_DRY=1): the plan and its token, what invalidates it, and with --plan the refusals the
#                                           apply would meet (plan-stale naming the labels that moved, the cut's codes), each printed as the apply prints it with dry=1 first in
#                                           the detail; the last line is `dry-run: N would refuse; nothing was changed`, the status 0 or 1.
#   release.sh push VERSION [--hotfix] [--plan T --approved W]     push the branch, open the pull request into master (or say "updated PR #N" when it is open)
#                                           With the answer release.notes_file the plan warns of the items of the VERSION section of CHANGELOG.md that the file
#                                           does not mention (an item is mentioned when its leading `backticked term`, else its first three words, is in the file,
#                                           whatever the case); a warning only. No answer, no check.
#                                           When master and the branch have no merge base (master is one snapshot commit, say) the plan has the line "join the history
#                                           of master": once approved, master is merged into the branch with -s ours --allow-unrelated-histories, in a temporary
#                                           worktree, as a commit of its own before the push, and only if the tree is unchanged; `start`, `status` and `finish` say so.
#                                           The plan names the push addresses of origin (git remote get-url --push --all origin) and its token covers them, as the
#                                           token of `finish` and of a cut that pushes (its record keeps them as push_dest) do: origin is read again right before the
#                                           push, which names origin, and a push that would go to other addresses (or an origin added or removed since) is not made.
#                                           Right before the push the secret scan of what it sends must pass (push-secret-scan: from the tip origin has for the branch,
#                                           asked live, else from origin's master, else the whole history of the head; gitleaks missing or a scan error refuses too).
#   release.sh finish VERSION [--hotfix] [--keep] [--ignore-checks WORDS] [--plan T --approved W]
#                                           after the checks pass: merge, tag, back-merge, delete the branch, push. The plan lists the pull request's checks
#                                           and refuses while they have not passed. Checks that were read and did not pass (failing, pending, rejected evidence, none
#                                           reported though the head has a workflow) and a missing pull request always refuse. Only checks that cannot be read (no gh, not
#                                           signed in, a failed lookup, another forge, no CI definition at the head), and checks that all passed though the head has no
#                                           workflow that could prove them (outside), can be passed over: with --ignore-checks, the person's words on why, and a recorded
#                                           pass of `verify` at exactly the released head. The words cover only the state the plan showed,
#                                           which its token binds; reason and words are recorded (checks_decide, the one place that decides).
#                                           With the answer release.finish_check (a command line or a list of words, {version} replaced) the plan lists it, and once
#                                           the plan is approved it runs in a copy of the branch before any merge, tag or push; a non-zero exit refuses, nothing moved.
#                                           The section of VERSION in CHANGELOG.md on master and on develop is the branch's: entries of develop that the merge
#                                           puts into it go back under the unreleased heading before the tag; any other difference refuses (finish_changelog), as
#                                           any difference does on the open release branch that a hotfix goes into.
#                                           Before the intent record, the tag, the push or any ref, the secret scan of the commits it puts on master (and the tag,
#                                           which is on the master merge) and on the second target must pass (finish-secret-scan: from the tip origin has, asked
#                                           live, else from the commits origin has on any ref when it lacks the branch, else the whole history; or the branch
#                                           before the merge when nothing is pushed; to the new tip; gitleaks missing or a scan error refuses too).
#                                           Then it prints the steps of the answer release.after_steps ({version} replaced) as "after the release: [pending]
#                                           NAME (WHO): COMMAND" lines, never runs them, and records them as pending in STATE/release/PROJECT-VERSION.after.json
#                                           ({schema: 2, steps: [{name, command, who, evidence_hint, state, done_at, evidence}]}) for `status`, which shows
#                                           the recorded steps, the done ones first (the answer as it is now when there is no record).
#                                           With the answer release.tag_sign true the finish is in two steps around the owner's signature (ts_*, above the verbs): the
#                                           apply of the plan checks as above, builds the merges, records them (state prepared) and holds them under refs/qargi/pending/
#                                           VERSION/master and .../second, and exits 4 with nothing tagged, moved or pushed (finish again changes nothing and exits 4); the
#                                           owner runs sign-tag; finish then shows the plan of the push, whose own token and the owner's words it needs (never the token of the
#                                           preparation or the cut's), rechecks everything and makes one atomic push of the three refs, each leased (one push address only).
#   release.sh sign-tag VERSION [--hotfix] --key FILE | --request [--renew] | --signature FILE
#                                           the owner signs the tag of a prepared finish, at their own terminal: the parents of the merges and the local branches checked, the
#                                           project, version, full target id, merge parents and push destination shown, then lib/owner_sig.py sign() in the namespace git
#                                           (touch and PIN for a security key), git mktag, the object verified by its id, recorded (signed), refs/tags/VERSION made create-only.
#                                           Or on the owner's signing machine, from a request: --request makes the same checks, then writes the payload (the tag object
#                                           without its signature, the tagger read once) and the request file beside it in STATE/sign-requests/PROJECT-VERSION-tag/ (mode
#                                           0700) and records them as .request of the record: the state stays prepared, no ref moves, nothing is signed. Run again while it
#                                           is open (72 hours) it shows the same request (the same bytes); --renew, or a request past its expiry, makes a new one, whose old
#                                           signature then fits nothing. --signature FILE takes the owner's signature of it (ssh-keygen -Y sign -n git over the payload file):
#                                           an open request (sign-request-none, sign-request-expired), nothing moved since (sign-request-stale; a missing pending ref is not
#                                           made again), the payload rebuilt from the record is the one requested (sign-request-mismatch), lib/owner_sig.py accept() (the
#                                           rules of verify(): the key listed now, touch and PIN for an sk key); then the same tail as --key: the tag object is the payload and
#                                           the canonical armour. On a signed finish the same FILE verifies again; another one, or any state after it, is sign-request-used.
#                                           --key, --request and --signature exclude each other (exit 2). The lead or the owner runs them, never a member: exit 2 in a member
#                                           run, a nested call or under QARGI_ACTOR, and when release.tag_sign is not true. Giving the preparation up, or completing the
#                                           finish, removes the request directory. With the owner answer owner.signing request, --key is refused (sign-on-host-off, exit 1,
#                                           before the key is touched); --request and --signature FILE are unaffected.
#   release.sh step VERSION NAME [--evidence TEXT] [--again]
#                                           marks the recorded after-step NAME of VERSION done, with the time and the evidence text; a step whose answer has an
#                                           evidence needs --evidence; an unknown name or version is refused; a step already done is refused unless --again.
#                                           Lead only (the guard refuses it to a member). It changes only the record: the command is never run.
#
#   release.sh assets VERSION [--recreate]  build the release files of the tag VERSION: a clean detached worktree of the tag under STATE/release-assets/,
#                                           the project's answer release.assets_command run in it (a command line, or a list of words with {version}
#                                           replaced; QARGI_RELEASE_VERSION is set; refused with a message when unset), the worktree recorded under
#                                           STATE/release/ so that `sign` and `publish` take the files from it. Prints where the files are and the next
#                                           command (`qargi release sign VERSION` when release.sign is set). An existing asset worktree is kept unless
#                                           --recreate. Lead only (refused in a member run and when QARGI_NESTED is set); no plan token: it runs the
#                                           command the lead put in the answers, on the tag, and changes no branch.
#   release.sh sign VERSION [--request | --signature FILE]
#                                           sign the release files as one checksum list, PROJECT-VERSION.SHA256SUMS (lib/release_sign.py list_text: the
#                                           project, the version, the tag object, its commit and the time, then `SHA256  NAME` for every file of
#                                           release.assets, sorted; sha256sum -c passes on it), written beside the release files with its .sig. Without an
#                                           option the owner signs it here with release.sign.key (lib/owner_sig.py sign(), through release_sign.py
#                                           sign-list: the installed code, ssh-keygen from a fixed system path, an environment built from nothing, the fixed
#                                           namespace qargi-release-file/1, the key listed for owner.principal in the owner signers file; each file read once
#                                           and the list shown before the key is asked). --request writes the list and its request (qargi-sign-request/1, kind
#                                           release-files) into STATE/sign-requests/PROJECT-VERSION-files/ (mode 0700) for the owner's signing machine and
#                                           records it in STATE/release/PROJECT-VERSION.sign-request.json: nothing is signed, nothing is written beside the
#                                           files; run again while it is open (72 hours) and the files are as listed it shows the same bytes. --signature
#                                           FILE takes the owner's signature of it (release_sign.py list-accept): an open request (sign-request-none,
#                                           sign-request-expired), made for the tag object as it is now and every listed file still as listed
#                                           (sign-request-stale), the list rebuilt from the record is the one requested (sign-request-mismatch),
#                                           lib/owner_sig.py accept(); taken in once (the same FILE again verifies and changes nothing; another is
#                                           sign-request-used), and the request's directory under STATE/sign-requests/ is then removed (the record
#                                           keeps used_at). With the owner answer owner.signing request, signing here without an option is refused (sign-on-host-off,
#                                           exit 1, before the key or the terminal is looked at); --request and --signature FILE are unaffected.
#                                           After a signature release.sign.verify_command runs confined (release_sign.py verify-run) and the result is
#                                           recorded under STATE/release/. Only from the tag, because the release files are built from the tagged commit:
#                                           after `finish`, before `publish`; the tag must be an annotated tag. The repository's HEAD must be the commit of
#                                           the tag VERSION, on master or detached, with no tracked file modified (when `assets` built the files, the files
#                                           are those of its worktree, which must be at the tag instead). ssh-keygen asks on the person's own terminal, so
#                                           the passphrase or PIN is typed there and never passes through qargi. Refused when stdin is no terminal (without
#                                           an option), in a member run, when QARGI_NESTED is set and when the project has no release.sign (signing is
#                                           optional and off by default; exit 2); the guard refuses it to a member too.
#                                           The verify command is an argv list, run without a shell, after the signing, with a minimal environment, no
#                                           terminal and, where the host has bwrap, no device but the standard ones, no network and the files read-only.
#
#   release.sh publish VERSION [--plan T --approved W] [--asset FILE]... [--asset-dir DIR]... [--notes-file FILE]
#                                           create the GitHub release of the tag VERSION (gh release create --verify-tag, through
#                                           QARGI_GH) with the tag's changelog section as notes; for a tag pushed before the release
#                                           workflow existed. Refuses when the release exists, the tag is missing or the section is empty.
#                                           The files of --asset, of every regular file of --asset-dir and of the answer release.assets (names or globs,
#                                           {version} replaced) are attached by the same gh release create. A relative name is taken in the asset worktree
#                                           of `assets` when there is one, else in the repository; a full path must lie in a worktree of the repository. The notes are --notes-file, else the answer
#                                           release.notes_file ({version} replaced), else the changelog section. A changelog section over the 125000
#                                           characters of a release page is shortened by lib/release_notes.py (what the plan shows and the token covers);
#                                           a notes file over it is refused (release-notes-too-long). When release.sign is
#                                           set it refuses until `sign` recorded an ok for VERSION, the list and its .sig are as signed, made for the tag
#                                           object as it is now, and the owner's signature verifies now; the list and its .sig are attached, and every
#                                           other asset must be in the list by name and sha256. The plan token covers the notes and the hash of every asset.
#
#   release.sh site VERSION [--plan T --approved W]
#                                           (the push of the site branch is held to the secret scan of what it sends, as `push` is: push-secret-scan)
#                                           build the documentation site of the tag VERSION and commit it on the detached site branch (answers site.branch,
#                                           default gh-pages when repo.detached lists it, and site.config, default site/site.json, whose folder pages/ holds
#                                           the hand pages). Only when site.enabled is true. The source is the tag's tree (git archive), the generator is
#                                           lib/site.py; the work is done in a temporary worktree of the site branch, which moves by update-ref only after
#                                           the commit, so no working tree is touched. The commit sets "release" in the site.json; the build checks the site and its output (_site/) is not committed, a Pages build of the branch needing _site/ empty.
#                                           With an origin it then pushes the site branch to origin (a plain push, no force) and, once the push has succeeded, journals it (verb release:site, from what origin had to the new commit,
#                                           as the push reported them) when origin's one push address is its fetch address, which the line names, so a run prepared before the push
#                                           still verifies; with several push addresses, or one that is not the fetch address, nothing is journaled and it says why; a push that fails is not journaled, leaves the commit on the local site branch, says so and prints the manual push command,
#                                           and running the verb again pushes it (a site branch that is the build of VERSION already but is not on origin is pushed, not skipped). Without an origin nothing is pushed.
#                                           Refused in a member run and when QARGI_NESTED is set. Under the approved cut that has a site step and whose record says site_push (a cut planned with an origin), `finish` does this step itself after its own push, under the cut's approval; for a cut without site_push `finish` ends with the next line and `site --plan CUT` is refused:
#                                           the release is final first; a failure of the site step leaves the release as it is, makes finish exit non-zero and names the retry (release site VERSION --plan TOKEN).
#                                           A finish without a cut (its own plan) ends with "next: qargi release site VERSION" (the methodology's after_release step), and `status`
#                                           says whether the site of VERSION is built and pushed, both only when site.enabled is true.
#
# The layout of what a release updates is the project's: the answers release.version_file (default VERSION; none: the project has no such file),
# release.changelog.unreleased and .released (heading templates; default '## [Unreleased]' and '## [{version}] - {date}'), release.man_pages (default
# man/*.1), release.version_files (other files that carry the version; checked, never bumped), release.test_command (what `verify` runs; default test_command) and release.preflight (an argv list, {version} replaced, run by `start` and
# `push` before they change anything; a non-zero exit refuses; for a hotfix `start` does not run it, master lacking the content the hotfix brings, and `push` does, in a copy of the branch). release.hotfix_preflight (the same forms) is what `push` runs for a hotfix instead of release.preflight. lib/release_layout.py checks and applies them.
#
# Options for all: --project P, --date D. Pushing, merging and tagging need the plan token and an approval.
. "$(dirname "$0")/lib.sh"

verb=${1:-}; shift || true
STRICT=''; VER='' PROJ='' DATE='' PLAN_ARG='' APPROVED='' HOTFIX='' KEEP='' RESOLVED='' ALLOW_EMPTY='' NOTES_OPT='' FIXPUSH='' FIXREC='' DRY_RUN='' IGNORE_CHECKS='' IGNORE_SET='' IGNORED='' RECREATE='' STEPNAME='' EVIDENCE='' EVIDENCE_SET='' AGAIN='' WAIVE_ENV='' WAIVE_SET='' QUEUE_WAIT='' SIGNKEY='' SIGNKEY_SET='' SIGREQ='' SIGFILE='' SIGFILE_SET='' RENEW=''; ASSETS=() ASSET_DIRS=()
# shellcheck disable=SC2034  # WAIVE_ENV and WAIVE_SET are read by suite_env_prepare (gitflow.sh)
while [ $# -gt 0 ]; do
  case $1 in
    --waive-environment) need_val "$1" $#; WAIVE_ENV=$2; WAIVE_SET=1; shift 2;;
    --queue-wait) need_val "$1" $#; QUEUE_WAIT=$2; case $QUEUE_WAIT in ''|*[!0-9]*) usage_die "--queue-wait takes a whole number of seconds (0 refuses at once when the slot is not free)";; esac; shift 2;;
    --project) need_val "$1" $#; PROJ=$2; shift 2;; --date) need_val "$1" $#; DATE=$2; shift 2;; --plan) need_val "$1" $#; PLAN_ARG=$2; shift 2;;
    --approved) need_val "$1" $#; APPROVED=$2; shift 2;;
    --asset) need_val "$1" $#; ASSETS+=("$2"); shift 2;; --asset-dir) need_val "$1" $#; ASSET_DIRS+=("$2"); shift 2;; --recreate) RECREATE=1; shift;; --notes-file) need_val "$1" $#; NOTES_OPT=$2; shift 2;;
    --push) FIXPUSH=1; shift;; --record) FIXREC=1; shift;; --dry-run) DRY_RUN=1; shift;; --ignore-checks) need_val "$1" $#; IGNORE_CHECKS=$2; IGNORE_SET=1; shift 2;;
    --hotfix) HOTFIX=1; shift;; --keep) KEEP=1; shift;; --resolved) RESOLVED=1; shift;; --allow-empty-notes) ALLOW_EMPTY=1; shift;;
    --strict) STRICT=1; shift;;
    --evidence) need_val "$1" $#; EVIDENCE=$2; EVIDENCE_SET=1; shift 2;; --again) AGAIN=1; shift;;
    --key) need_val "$1" $#; SIGNKEY=$2; SIGNKEY_SET=1; shift 2;;
    --request) SIGREQ=1; shift;; --signature) need_val "$1" $#; SIGFILE=$2; SIGFILE_SET=1; shift 2;; --renew) RENEW=1; shift;;
    -*) usage_die "unknown option $1";;
    *) if [ "$verb" = step ] && [ -n "$VER" ] && [ -z "$STEPNAME" ]; then STEPNAME=$1; else VER=$1; fi; shift;;
  esac
done
[ "$verb" = publish ] || { [ ${#ASSETS[@]} -eq 0 ] && [ ${#ASSET_DIRS[@]} -eq 0 ] && [ -z "$NOTES_OPT" ]; } || usage_die "--asset, --asset-dir and --notes-file belong to release publish"
[ "$verb" = assets ] || [ -z "$RECREATE" ] || usage_die "--recreate belongs to release assets"
[ "$verb" = step ] || [ -z "$EVIDENCE_SET" ] || usage_die "--evidence and --again belong to release step (--again also to release plan)"
[ "$verb" = step ] || [ "$verb" = plan ] || [ -z "$AGAIN" ] || usage_die "--evidence and --again belong to release step (--again also to release plan)"
[ "$verb" = verify ] || [ -z "$STRICT" ] || usage_die "--strict belongs to release verify"
[ "$verb" = sign-tag ] || [ -z "$SIGNKEY_SET" ] || usage_die "--key belongs to release sign-tag"
[ "$verb" = sign-tag ] || [ -z "$RENEW" ] || usage_die "--renew belongs to release sign-tag"
[ "$verb" = sign-tag ] || [ "$verb" = sign ] || [ -z "$SIGREQ$SIGFILE_SET" ] || usage_die "--request and --signature belong to release sign-tag and release sign"
[ "$(( ${SIGNKEY_SET:-0} + ${SIGREQ:-0} + ${SIGFILE_SET:-0} ))" -le 1 ] || usage_die "--key, --request and --signature exclude each other: --key signs here, --request writes the request the owner signs on their signing machine, --signature FILE takes that signature in"
[ -z "$RENEW" ] || [ -n "$SIGREQ" ] || usage_die "--renew belongs to --request: release sign-tag VERSION --request --renew"
[ -z "$SIGFILE_SET" ] || [ -n "$SIGFILE" ] || usage_die "--signature needs the signature file (the .sig ssh-keygen -Y sign wrote)"
[ "$verb" = verify ] || [ -z "$WAIVE_SET" ] || usage_die "--waive-environment belongs to release verify"
[ "$verb" = verify ] || [ -z "$QUEUE_WAIT" ] || usage_die "--queue-wait belongs to release verify"
[ "$verb" = fix ] || [ -z "$FIXPUSH" ] || usage_die "--push belongs to release fix"
[ "$verb" = fix ] || [ -z "$FIXREC" ] || usage_die "--record belongs to release fix"
[ -z "$FIXREC" ] || [ -z "$FIXPUSH" ] || usage_die "--record and --push are two ways of taking a fix in: --record journals the commits and asks nothing, --push is release push"
[ -z "$FIXREC" ] || [ -z "$PLAN_ARG$APPROVED" ] || usage_die "--record asks for no plan and no approval: it records a fact, it takes neither --plan nor --approved"
[ "$verb" = finish ] || [ -z "$IGNORE_SET" ] || usage_die "--ignore-checks belongs to release finish"
[ -z "$IGNORE_SET" ] || printf '%s' "$IGNORE_CHECKS" | grep -q '[^[:space:]]' || usage_die "--ignore-checks needs the reason, in the words you gave: --ignore-checks \"...\""
[ "$verb" != fix ] || [ -z "$FIXPUSH" ] || verb=push   # fix --push is push
[ -z "$DRY_RUN" ] || [ "$verb" = start ] || [ "$verb" = push ] || usage_die "--dry-run belongs to release start, release push and release fix --push"
export PLAN_ARG RESOLVED   # need_plan reads PLAN_ARG; merge_step reads RESOLVED

[ -n "$VER" ] || usage_die "usage: qargi release plan|start|status|verify|fix|push|finish|sign-tag|step|assets|sign|publish|site VERSION [--hotfix] [--project P]"
printf '%s' "$VER" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$' || usage_die "'$VER' is not a version like 0.1.1"
. "$(dirname "$0")/gitflow.sh"
PSF=/dev/null DRYTMP=''   # PSF: the text of the plan, kept for a dry run (tee in the plan of start and push), so --plan can be compared with it; DRYTMP: a scratch directory of the dry run
[ -z "$DRY_RUN" ] || { dry_on; PSF=$(mktemp) || fail "could not make a temporary file"; }   # QARGI_DRY=1 before anything reads the project: from here the helpers that write stop and g and ghq pass only what reads
project_load "release $verb"
read -r REL_PAT HOT_PAT < <(python3 -I - "$(dirname "$0")" "$METH" <<'PY'
import sys; sys.path.insert(0, sys.argv[1]); import methodology as M
b = M.load(sys.argv[2])[2]["branches"]
print(b["release"], b.get("hotfix", "hotfix/{version}"))
PY
) || exit 1
if [ -n "$HOTFIX" ]; then BR=${HOT_PAT//\{version\}/$VER} BASE=master KIND=hotfix; else BR=${REL_PAT//\{version\}/$VER} BASE=develop KIND=release; fi
RELPREFIX=${REL_PAT%%\{version\}*}
RL=$(dirname "$0")/release_layout.py
# the layout answers (see the head of this file): the version file, the manual pages, the test command of `verify`
VFILE=$(jq -r '(.release? // {}) | .version_file // "VERSION"' "$af"); VFILE_SET=$(jq -r '(.release? // {}) | has("version_file")' "$af")
RTC=$(jq -r '(.release? // {}) | .test_command // empty | if type == "array" then map(@sh) | join(" ") else . end' "$af"); [ -z "$RTC" ] || TESTCMD=$RTC
# the declared gates (the answer gates; lib/gates.py) replace test_command and release.test_command: a release runs the feature-tier gates, then the release-tier gates
case $verb in start|status|verify|push|finish) gates_load feature release; [ -z "$GATES" ] || RTC='';; esac
# verify.environment (lib/suite_env.py): the declaration, and the id that `verified` selects the suite record by; status only reports a finding. Refused where the
# verb makes a suite run or reads the record (start and finish read it through verified; push does neither, so a declaration edited by hand does not stop a push)
case $verb in status) suite_env_load report;; start|verify|finish) suite_env_load refuse;; esac
# ci_scan DIR -> compares the jobs of DIR/.github/workflows with the declared gate names (lib/gates.py scan): a warning for each job that matches no gate
# name, is not listed in a gate's ci_jobs and is not in ci.not_gates; a note for each job a gate covers (ci_jobs), for each job whose name cannot be read
# (never a failure) and, with no gate declared, one note for all the jobs instead of a warning each; a warning for a listed name that no workflow has;
# and CI_UNMATCHED, how many jobs matched no name. Nothing is printed without workflows.
ci_scan() {
  local kind file job name unlisted=''
  CI_UNMATCHED=0
  while IFS=$'\t' read -r kind file job name; do
    case $kind in
      unmatched) CI_UNMATCHED=$((CI_UNMATCHED + 1))
                 if [ -n "${GATES:-}" ]; then echo "qargi: warning: CI job $job${name:+ ($name)} in $file matches no declared gate name (declared: $(jq -r 'map(.name) | join(", ")' <<<"$GATES"))" >&2
                 else unlisted="${unlisted:+$unlisted, }$job"; fi;;
      covered) echo "qargi: note: CI job $job in $file is covered by gate $name" >&2;;
      missing) case $name in
                 ci.not_gates) echo "qargi: warning: ci.not_gates lists $job, but no workflow has a job of that name or id" >&2;;
                 *) echo "qargi: warning: $name lists the CI job $job in ci_jobs, but no workflow has a job of that name or id" >&2;;
               esac;;
      unknown) if [ -n "$job" ]; then echo "qargi: note: CI job $job in $file: its name cannot be read, so it is not compared with the gates" >&2
               else echo "qargi: note: CI workflow $file: its jobs cannot be read, so they are not compared with the gates" >&2; fi;;
    esac
  done < <(pymod gates scan "$af" "$1" || true)
  [ -z "$unlisted" ] || echo "qargi: note: no gate is declared, so the CI jobs are not compared with gate names (jobs: $unlisted); declare gates, or list the jobs that are not gates in the answer ci.not_gates" >&2
}
GH=${QARGI_GH:-gh}   # the gh this script talks to (through ghq, lib/gitflow.sh); tests put a stub here
repo_slug() { jq -r '.repo.url' "$af" | sed 's|^https://[^/]*/||; s|\.git$||'; }
notes='' SITESRC='' ftmp='' UPSNAP=''   # the temporary file of `publish`, the extracted tag of `site`, the scratch directory of the checks of `finish` (and of `sign`), the upload snapshot of `publish`
PDEST=''   # the push addresses of origin that the plan of `finish` covered (SD_DEST; empty: no origin; -: the record of an interrupted finish does not name them)
PFP=''     # and their fingerprint (SD_FP), which the check before the deletion of origin's branch compares
FC_DROP=''   # the .master file `finish` wrote in this run for the merge into the second target, while that merge may still fail (finish_changelog)
rel_exit() {   # the one EXIT handler: what gitflow.sh cleans up (the worktree of bump_worktree too), the temporary files, and in a dry run the last line
  local rc=$?
  # a finish that ends with a failure while the .master file is this run's (the second merge failed without a conflict, say) removes it; a conflict (exit 3) keeps it
  # for the run with --resolved, and a file an earlier run wrote is never this run's
  if [ "$rc" != 0 ] && [ "$rc" != 3 ] && [ -n "$FC_DROP" ]; then rm -f -- "$FC_DROP"; fi
  [ -z "$notes" ] || rm -f "$notes"; [ -z "$SITESRC" ] || rm -rf "$SITESRC"; [ -z "$ftmp" ] || rm -rf "$ftmp"; [ -z "$UPSNAP" ] || rm -rf "$UPSNAP"
  [ "$PSF" = /dev/null ] || rm -f "$PSF"; [ -z "$DRYTMP" ] || rm -rf "$DRYTMP"
  bump_cleanup; on_exit
  dry_finish "$rc"
}
trap rel_exit EXIT
# gh_release_state TAG -> sets GHS to found|missing|noauth|nogh|unchecked (and GHWHY): does GitHub have a release for the tag? Read-only.
gh_release_state() {
  local out rc=0
  GHWHY='' GHS_FOR=$1
  # an empty -R would make gh ask about the repository of the current directory
  [ -n "$(repo_slug)" ] || { GHS=unchecked GHWHY="the project has no repo.url"; return 0; }
  command -v "$GH" >/dev/null 2>&1 || { GHS=nogh; return 0; }
  out=$(ghq -R "$(repo_slug)" release view "$1" 2>&1 </dev/null) || rc=$?
  if [ "$rc" = 0 ]; then GHS=found
  elif grep -qi 'auth login\|not logged in\|authentication' <<<"$out"; then GHS=noauth
  elif grep -qi 'release not found' <<<"$out"; then GHS=missing
  else GHS=unchecked; GHWHY=$(printf '%s' "$out" | grep -v '^[[:space:]]*$' | head -1 | cut -c1-120); fi
  return 0
}
# version_files_report REF: the answer release.version_files (other files that carry the version), checked at REF: each must contain VER as a whole
# version (release_layout.py has-version, the file on stdin). Prints nothing when the answer is not set (no answer, no check); otherwise one line, a
# warning naming the files that lack VER (a missing file lacks it too) and the fix, or that all carry it. Never a failure: `start` cannot refuse,
# because the files are bumped on the release branch it creates.
version_files_report() {
  local ref=$1 f bad='' n=0
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    n=$((n + 1))
    if g show "$ref:$f" 2>/dev/null | python3 -I "$RL" has-version - "$VER"; then :; else bad+="${bad:+, }$f"; fi
  done < <(jq -r '(.release? // {}).version_files // [] | .[]' "$af")
  [ "$n" -gt 0 ] || return 0
  if [ -n "$bad" ]; then echo "warning: release.version_files: $bad on $ref do not contain $VER: bump these on the release branch (qargi release fix $VER${HOTFIX:+ --hotfix} makes a worktree for it)"
  else echo "version files (release.version_files): all $n contain $VER"; fi
}
# notes_report: the answer release.notes_file ({version} replaced), when set: the file at the head of BR must mention every item of the VER section
# of the CHANGELOG.md there (the key of an item: its leading `backticked term`, else its first three words; release_layout.py notes-missing). The plan of
# `push` prints the ones it does not mention as a warning; it never refuses. No answer, no check.
notes_report() {
  local nfile ntmp stmp sect miss rc
  nfile=$(jq -r '(.release? // {}).notes_file // empty' "$af"); [ -n "$nfile" ] || return 0
  nfile=${nfile//\{version\}/$VER}
  ntmp=$(mktemp "$DA_STATE/.release-notes-chk.XXXXXX"); stmp=$(mktemp "$DA_STATE/.release-notes-chk.XXXXXX")
  if ! g show "$BR:$nfile" > "$ntmp" 2>/dev/null; then echo "warning: release.notes_file: $nfile is not a file on $BR, so the changelog items cannot be checked against it"
  elif g show "$BR:CHANGELOG.md" > "$stmp" 2>/dev/null && sect=$(bash "$(dirname "$0")/changelog_section.sh" "$VER" "$stmp" "$(jq -r '(.release? // {}).changelog.released // ""' "$af")" 2>/dev/null); then
    printf '%s\n' "$sect" > "$stmp"
    miss=$(python3 -I "$RL" notes-missing "$stmp" "$ntmp") && rc=0 || rc=$?
    if [ "$rc" = 1 ]; then
      echo "warning: $nfile on $BR does not mention these items of the $VER section of CHANGELOG.md (release.notes_file):"
      printf '%s\n' "$miss" | sed 's/^/  - /'
    else echo "notes (release.notes_file): $nfile mentions every item of the $VER section of CHANGELOG.md"; fi
  fi
  rm -f "$ntmp" "$stmp"
}
# tag_lack -> why refs/tags/VERSION gives no commit, when there is such a tag (no_commit_why); nothing when there is none. A lookup that failed is not a tag that is
# not there: every reader of the tag's commit asks this before it says so, or says nothing
tag_lack() {
  local o why
  if o=$(g rev-parse -q --verify "refs/tags/$VER" 2>/dev/null); then echo "the tag $VER (${o:0:12}) $(no_commit_why g "$o")"; return 0; fi
  why=$(LC_ALL=C g rev-parse -q --verify "refs/tags/$VER" 2>&1 >/dev/null) || :
  [ -z "$why" ] || echo "the tag $VER cannot be read: $(git_why "$why")"
}
# tag_none -> the same for a verb that needs the tag: its lack, or that there is no such tag
tag_none() { local l; l=$(tag_lack); echo "${l:-no tag $VER (qargi release finish $VER makes it)}"; }
# tag_checks: for a tag VER that exists, warnings (never a failure) about what stops it from being a published release:
# a tag workflow starts only if the tagged commit holds it, and a release must exist on GitHub for the tag
tag_checks() {
  local tc on lack
  tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || { lack=$(tag_lack); [ -z "$lack" ] || echo "warning: $lack; its release workflow and its GitHub release were not checked"; return 0; }
  on=$BR; branch_exists "$BR" || on=$BASE
  if g cat-file -e "$on:.github/workflows/release.yml" 2>/dev/null && ! g cat-file -e "$tc:.github/workflows/release.yml" 2>/dev/null; then
    echo "warning: tag $VER (${tc:0:7}) lacks .github/workflows/release.yml, which $on has: pushing a tag starts the release workflow only when the tagged commit contains it. Publish the release with: qargi release publish $VER"
  fi
  g remote get-url origin >/dev/null 2>&1 || return 0   # a tag nobody could have pushed has no release to look for
  gh_release_state "$VER"
  case $GHS in
    missing) echo "warning: tag $VER has no GitHub release. Publish it with: qargi release publish $VER";;
    nogh) echo "note: gh is not installed, so whether GitHub has a release for tag $VER was not checked";;
    noauth) echo "note: gh is not authenticated, so whether GitHub has a release for tag $VER was not checked (gh auth login)";;
    unchecked) echo "note: could not ask GitHub whether tag $VER has a release (${GHWHY:-no answer})";;
  esac
}
# The history of master. A master that shares no history with the release branch (for example one parentless snapshot commit) cannot be merged:
# git refuses "unrelated histories". `push` joins them first, in its plan: master is merged into the release branch keeping the release's tree,
# so the later `finish` is an ordinary --no-ff merge. unrelated_note says so in `start` and `status`; join_history does it.
unrelated_note() { echo "master and $BR share no history (no merge base; master may be one snapshot commit): qargi release push $VER${HOTFIX:+ --hotfix} joins the history of master first (a merge of master that keeps the release tree, in its plan), before CI runs, so that finish is an ordinary --no-ff merge"; }
# hotfix_develop_note -> prints, and returns 0, when a hotfix's second target would be develop (no release branch is open) and develop shares no history with
# master: finish could not merge the hotfix into develop, and no qargi verb joins develop to master by itself. The way out is a release (its push joins the
# history of master, its finish merges into master and develop), or one merge on develop by hand; either makes the hotfix finish an ordinary merge.
hotfix_develop_note() {
  [ "$KIND" = hotfix ] && branch_exists develop && branch_exists master && no_merge_base develop master && [ -z "$(open_release)" ] || return 1
  echo "develop and master share no history (no merge base) and no release is open, so finish could not merge $BR into develop (git refuses unrelated histories). Join them first: either the next release (qargi release start VERSION, qargi release push VERSION, qargi release finish VERSION: its push joins the history of master, its finish merges into master and develop), or by hand on develop: git switch develop && git merge -s ours --allow-unrelated-histories master (keeps develop's tree). Then finish the hotfix: qargi release finish $VER --hotfix"
}
# join_history SHA MASTER_SHA -> JOINED: a merge commit of master into the branch BR at SHA, made in a temporary worktree with -s ours
# --allow-unrelated-histories, and BR moved to it only when its tree is the tree of SHA and its parents are SHA and master. Otherwise nothing moved.
# MASTER_SHA is the master the plan showed (and its token covers): the join is refused when master is anywhere else now. The merge is mechanical: the
# lead's hooks do not run on it (core.hooksPath=/dev/null) and it is never signed (no passphrase prompt), as review apply makes its commits.
join_history() {
  local old=$1 m=$2 t0 t1 out
  [ -n "$m" ] && [ "$(sha_of master)" = "$m" ] || die "master is not at ${m:0:7}, where the plan showed it (it is at $(sha_of master | cut -c1-7)): nothing was changed; make the plan again (qargi release push $VER${HOTFIX:+ --hotfix})"
  t0=$(g rev-parse "$old^{tree}")
  worktree "$old"
  out=$(git -C "$WT" -c core.hooksPath=/dev/null merge -q --no-ff --no-gpg-sign -s ours --allow-unrelated-histories -m "Join the history of master" -m "master and $BR had no merge base. This merge keeps the tree of $BR as it was (-s ours), so the release changes nothing; it only makes the later merge into master an ordinary --no-ff merge." "$m" 2>&1) \
    || { cleanup; die "joining the history of master failed: $out"$'\n'"nothing was changed"; }
  JOINED=$(git -C "$WT" rev-parse HEAD); t1=$(git -C "$WT" rev-parse 'HEAD^{tree}')
  # the join as built carries no draft (.qargi-drafts/) into the branch, whatever edited it: refused by name before the tree check (the exit trap removes WT)
  merge_draft_gate "$old" "$JOINED" "release push" master "$KIND-$VER-join"
  if [ "$t0" != "$t1" ] || [ "$(git -C "$WT" rev-parse 'HEAD^1')" != "$old" ] || [ "$(git -C "$WT" rev-parse 'HEAD^2')" != "$m" ]; then
    cleanup; die "the join with master would change the tree of $BR (${t0:0:7} before, ${t1:0:7} after) or is not a merge of $BR and master: refused, nothing was changed"
  fi
  cleanup
  g update-ref "refs/heads/$BR" "$JOINED" "$old" || die "could not move $BR to the join commit (it moved meanwhile?); nothing was pushed"
  journal_ref "$REPO" "refs/heads/$BR" "$old" "$JOINED" "$KIND:join"
  wt_follow "$BR" "$JOINED"
}
# push_draft_gate HEAD -> refuses (draft-not-mergeable, exit 1, nothing pushed) when the commit HEAD, the head release push sends to origin/BR, adds or changes a
# path under .qargi-drafts/ since it parted from master (draft_gate; every path of HEAD when the two share no history, or when there is no master): a release fix
# commit that carries a draft would otherwise reach origin before finish refuses it, and a push cannot be taken back. It is run on the pinned head before the plan
# is offered (so also before an apply's gate) and again on the head that is pushed, the join commit included, right before the push.
# shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
push_draft_gate() {
  REFUSE_MORE="the head ${1:0:12} of $BR carries them; nothing was pushed"
  if branch_exists master; then draft_gate "$1" master "release push" "$BR"
  else draft_diff_gate "release push" "$BR" "$BR" "$(empty_tree)" "$1"; fi
  REFUSE_MORE=''
}
# rel_trailer_load -> the attribution rule (trailer_load, lib/gitflow.sh). The release verbs merge into master and develop whatever repo.long_lived names, so a commit that
# one of the two holds is never read here: history that is published is not to be rewritten for a release.
rel_trailer_load() {
  local b
  [ -n "$TRAILER_LOADED" ] || trailer_load
  [ -n "$TRAILER_ON" ] || return 0
  for b in '[m]aster' '[d]evelop'; do
    case " ${TRAILER_NOT[*]-} " in *" --glob=refs/heads/$b "*) ;; *) TRAILER_NOT+=("--glob=refs/heads/$b");; esac
  done
}
# rel_trailer_clear BRANCH VERSION-ARGS HEAD FROM TIP -> how a commit of the release or hotfix branch BRANCH at HEAD is reworded, for the more line (VERSION-ARGS:
# what follows qargi release fix; FROM: the branch it starts from; TIP: the commit origin has BRANCH at, empty when origin has no such branch or there is none).
# While origin has no such branch: from master, which the branch descends from in the usual case, else (master shares no history with it yet, say) from where it left
# FROM, so that no commit of develop is written anew; and on a detached HEAD, since ref record --rewrite moves the branch itself, from the commit it is at. ref record
# refuses a branch that origin has, so there only the commits above TIP can be reworded, with git on the branch: the push stays a plain one.
rel_trailer_clear() {
  local br=$1 from=master
  if [ -n "$5" ]; then
    printf '%s' "Reword them on $br in the worktree of qargi release fix $2, only commits origin does not have (it has $br at ${5:0:12}): git commit --amend for the tip, or git rebase -i --rebase-merges ${5:0:12} with reword for an older one. A merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word"
    return 0
  fi
  if ! g merge-base --is-ancestor master "$3" 2>/dev/null; then from=$(g merge-base "$4" "$3" 2>/dev/null) || from=''; from=${from:0:12}; fi
  printf '%s' "Reword them on $br in the worktree of qargi release fix $2, with its HEAD detached (git switch --detach; then git commit --amend for the tip, or git rebase -i --rebase-merges ${from:-master} with reword for an older one). A merge above it that was resolved by hand is made again and conflicts again: resolve it to the same content, since ref record needs the same tree, and run git commit --no-edit before git rebase --continue, which drops a merge that was resolved to the branch's own content without a word. Then qargi ref record --rewrite $br OLD NEW --why TEXT moves $br from OLD to NEW"
  if g remote get-url origin >/dev/null 2>&1; then
    printf '%s' " while origin has no such branch, and git switch $br takes it up again. A cut that stood at a commit written anew no longer covers the branch: release push then takes its own plan and the owner's words"
  else
    printf '%s' ", and git switch $br takes it up again. Then run qargi release verify $2 again: without an origin release finish needs a passing run at the new head. A cut that stood at a commit written anew no longer covers the branch: release finish then takes its own plan and the owner's words"
  fi
}
# rel_trailer_gate VERB HEAD -> under review.trailer_policy reject refuses (finish-trailer-rejected, exit 1) when a commit of the release or hotfix branch at HEAD that no
# long-lived branch holds has a line the rule refuses (trailer_gate). A hotfix is read the same way with a release open: a commit it took from that release branch is on
# no long-lived branch yet and would reach master with it. The more line says how such a commit is reworded (rel_trailer_clear).
rel_trailer_gate() {
  local clear at
  rel_trailer_load
  [ -n "$TRAILER_ON" ] || return 0
  at=$(remote_was "$BR")
  clear=$(rel_trailer_clear "$BR" "$VER${HOTFIX:+ --hotfix}" "$2" "$BASE" "$at")
  [ -z "$at" ] || clear+=". That is where origin had it at the last fetch, and qargi never force-pushes: for a commit that is there already the owner replaces origin's branch by hand, or the version is abandoned"
  trailer_gate "$1" "$BR" "$2" "$clear"
}
# rel_second_trailers TIP -> under the rule, for a hotfix whose finish goes into the open release branch ($second) and pushes: refuses (finish-trailer-rejected, exit 1)
# when a commit of that branch at TIP that no long-lived branch and not origin's copy of it holds has a refused line. The push of the finish would be the first to publish
# that commit, and a branch origin has is not reworded any more. A line origin has already does not stop the hotfix. What origin has is asked live, where the push goes
# (push_tip), never read from a remote-tracking ref, and only when there is a line at all; an answer that cannot be had fails. When the address git fetches from has such a
# commit and a push address lacks it, the way out is to bring that address level by hand. A finish that does not push (no origin, or
# a cut without a push step) publishes nothing, the commit can be reworded after it as before, and the finish of the release itself reads it: nothing is read here.
rel_second_trailers() {
  local at='' rc=0 v=${second#"$RELPREFIX"} why clear seen
  rel_trailer_load
  [ -n "$TRAILER_ON" ] && [ "$second" != develop ] && [ -n "$pdest" ] || return 0
  if [ -n "$CUT" ] && ! jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null 2>&1; then return 0; fi
  trailer_scan "$1" || rc=$?
  [ "$rc" != 0 ] || return 0
  v=${v%"${REL_PAT#*\{version\}}"}
  why="this finish pushes $second too, the check of the attribution lines of its commits does not pass, and which of them origin has already"
  push_tip "$second"
  case $RSTATE in
    found) GIT_NO_REPLACE_OBJECTS=1 g cat-file -e "$RTIP^{commit}" 2>/dev/null \
        || fail "release finish: $why cannot be told: origin has $second at ${RTIP:0:12}, which is not in this repository. Nothing was merged, moved or pushed; run git fetch origin, reconcile $second with origin/$second, then run the finish again"
      at=$RTIP; TRAILER_NOT+=("$at");;
    absent) ;;
    *) fail "release finish: $why could not be asked (${RWHY:-no answer}). Nothing was merged, moved or pushed; run the finish again when origin answers";;
  esac
  clear="$(rel_trailer_clear "$second" "$v" "$1" develop "$at")"
  if origin_push_differs; then   # the address git fetches from can have a commit that a push address lacks: ref record refuses the branch, and a reworded one would not go there
    rc=0; trailer_scan "$1" || rc=$?; seen="$rc $TRAILER_N $TRAILER_WHY"
    remote_tip "$second"
    if [ "$rc" != 0 ] && [ "$RSTATE" = found ] && GIT_NO_REPLACE_OBJECTS=1 g cat-file -e "$RTIP^{commit}" 2>/dev/null; then
      TRAILER_NOT+=("$RTIP"); rc=0; trailer_scan "$1" || rc=$?; unset 'TRAILER_NOT[-1]'
      [ "$seen" = "$rc $TRAILER_N $TRAILER_WHY" ] \
        || clear="The addresses of origin do not agree on $second: the one git fetches from has it at ${RTIP:0:12}, with such a commit in it, and an address this finish pushes to lacks that commit. It cannot be reworded any more (qargi ref record refuses a branch that origin has). Bring the other address level by hand first (git push ADDRESS $RTIP:refs/heads/$second); qargi does not make that push"
    fi
  fi
  trailer_gate "release finish" "$second" "$1" "They are commits of the open release branch, not of $BR: this finish merges the hotfix into $second and pushes it, and a commit that origin has is not reworded any more. $clear. Then run qargi release finish $VER --hotfix again"
  [ -z "$at" ] || unset 'TRAILER_NOT[-1]'
}
# rel_trailer_plan HEAD -> with the rule on, the line of the plan (trailer_plan_line), and under a release cut that the cut does not cover the rule: a step under the cut
# is not held to its own token, which has the rule in it. Prints nothing with the rule off.
rel_trailer_plan() {
  [ -n "$TRAILER_ON" ] || return 0
  trailer_plan_line "$BR" "$1"
  [ -z "$CUT" ] || echo "  the token of the cut $PLAN_ARG does not cover this rule: the step reads the rule as the answers hold it now"
}
# rel_merge_trailers MERGED INTO TARGET KEY -> under the rule, a merge of release finish as built (MERGED, into the commit INTO of the branch TARGET; KEY is merge_step's),
# before any ref moves: its own message, where a hook or a template can add a line (trailer_merge_gate), then every commit it brings onto TARGET (trailer_gate over the
# merge): a merge made by hand is held to its first two parents only, so what stands behind another one would arrive unread. The commits TARGET holds already are not new
# to it: for a hotfix that goes into the open release branch that branch is no long-lived one, so its tip is left out here (rel_second_trailers read what the push of it
# would publish, and its own finish reads all of it).
# The files that keep the merge for the next run (the .done file of a resolution, the .master file) are named with the commands that remove them. Nothing merged
# (MERGED is INTO): nothing is read. The refusal removes nothing but this run's own .master file (FC_DROP, rel_exit).
rel_merge_trailers() {
  local m=$1 into=$2 target=$3 res=$DA_STATE/conflicts/$PROJ-$4.done parked=$DA_STATE/conflicts/$PROJ-$k2 kept='' cmds='' made
  rel_trailer_load
  [ -n "$TRAILER_ON" ] && [ "$m" != "$into" ] || return 0
  if [ -f "$res" ]; then kept=$res cmds="rm $res"; fi
  if [ "$target" = master ]; then
    if [ -f "$mfile" ]; then kept+=${kept:+ and }$mfile cmds+=${cmds:+; }"rm $mfile"; fi
    # a second merge that waits for its resolution was begun on this master merge, so it goes with it
    [ -z "$kept" ] || [ ! -d "$parked" ] || cmds+="; git -C $REPO worktree remove --force $parked"
    made="master and $BR"
  else made="$target and the merge into master"; fi
  [ -z "$kept" ] || kept=". The merge is kept in $kept and would be used again: $cmds, then run the finish again without --resolved"
  trailer_merge_gate "release finish" "$BR" "$m" "qargi did not write that line: a commit-msg or prepare-commit-msg hook, a commit template or the runtime's attribution text added it. Remove it there (git config core.hooksPath, .git/hooks, commit.template), then run qargi release finish $VER${HOTFIX:+ --hotfix} again$kept" "the merge this finish made into $target"
  TRAILER_NOT+=("$into")
  trailer_gate "release finish" "$BR" "$m" "They came in with the merge into $target as built (${m:0:12}): the commits of $BR at the head the plan covers have no such line. The merge has to be made anew, from $made alone$kept"
  unset 'TRAILER_NOT[-1]'
}
# join_blocker BRANCH -> prints why the join would be refused for a checked-out BRANCH, or which worktree it would leave behind (nothing for neither): need_free_wt lets only a clean worktree
# under qargi's worktree root hold it
join_blocker() {
  local h w
  h=$(held "$1"); [ -n "$h" ] || return 0
  w=$(wt_of "$1")
  if [ -z "$w" ]; then echo "$1 is checked out in $h, which is not a worktree qargi made under its root: the join will be refused until it is checked out elsewhere (leave the branch there, or remove that worktree)"; return 0; fi
  if h=$(wt_torn "$w"); then echo "$1 is checked out in $w: $h. The join moves the branch, and that worktree stays as it is"; return 0; fi
  ! wt_dirty "$w" >/dev/null || echo "$1 is checked out in $w, which has uncommitted changes: the join will be refused until they are committed or discarded"
}
open_release() { g for-each-ref --format='%(refname:short)' "refs/heads/${RELPREFIX}*"; }   # the open release branches
# suite_verdict BRANCH -> SV_TEXT, the last whole-suite run recorded for the branch ("pass at this head (command: C; ran AT)"; empty when none was
# recorded), and SV_NOTE, set when release.test_command is set and is not the command of that run: the run is then not the release gate; and, a line of its own, when
# the pass at the head of the branch was made on another host (remote_pass_note): in the words the release verbs refuse it with, a note that changes nothing they accept.
suite_verdict() {
  local f cur res at cmd took mode rp
  SV_TEXT='' SV_NOTE=''
  f=$(rec "$1"); [ -f "$f" ] || return 0
  cur=$(jq -r '.sha // empty' "$f" 2>/dev/null) || return 0; [ -n "$cur" ] || return 0
  # a run made under another declaration or launcher (or none) does not count (verified): it is not reported as a verdict, and suite_env_status says why
  [ "$(jq -r '.environment.id // ""' "$f" 2>/dev/null)" = "${SUITE_ENV_ID:-}" ] || return 0
  res=$(jq -r '.result // "?"' "$f"); at=$(jq -r '.at // "an unknown time"' "$f"); cmd=$(jq -r '.command // "an unknown command"' "$f")
  took=$(jq -r 'if (.seconds | type) == "number" then "took \(.seconds)s" else empty end' "$f"); mode=$(jq -r '.mode // empty' "$f")
  SV_TEXT="$res at $([ "$cur" = "$(sha_of "$1")" ] && echo 'this head' || echo 'an older head') (command: $cmd; ran $at${took:+; $took}${mode:+; $mode})"
  if [ -n "$RTC" ] && [ "$RTC" != "$cmd" ]; then
    SV_NOTE="  note: release.test_command is \"$RTC\", not the command of that run: it is not the release gate (qargi release verify $VER runs it)"
  elif [ -n "$TESTCMD" ] && [ "$TESTCMD" != "$cmd" ]; then
    SV_NOTE="  note: the test command is now \"$TESTCMD\", not the command of that run: a release does not start from it (qargi release verify $VER runs the current one)"
  fi
  rp=$(remote_pass_note "$1" "$(sha_of "$1")")
  [ -z "$rp" ] || SV_NOTE+="${SV_NOTE:+$'\n'}  note: $rp"
}

# The signing of a release (lib/release_sign.py holds the answers' checks and the record). The record of VER is a file under STATE/release/.
RS=$(dirname "$0")/release_sign.py
RN=$(dirname "$0")/release_notes.py
SIGNREC=$DA_STATE/release/$PROJ-$VER.sign.json
# signers_warn RECEIPT: once per command, when a verification of an owner signature (its receipt, JSON with signers_path and unprotected) read the
# fallback owner signers file of the qargi home rather than /etc/qargi/owner_signers, the warning line that says so. Every release verb that verifies
# an owner signature calls it: sign-tag, finish (the plan of the push), sign, publish, status, and assets and site under release.tag_sign
SIGNERS_WARNED=''
signers_warn() {
  [ -z "$SIGNERS_WARNED" ] && [ "$(jq -r '.unprotected // false' <<<"${1:-null}" 2>/dev/null)" = true ] || return 0
  SIGNERS_WARNED=1
  echo "warning: the owner signers file $(jq -r '.signers_path // empty' <<<"$1") is unprotected: not protected from this user (the file of the qargi home, which anything that runs as this user can rewrite; /etc/qargi/owner_signers, owned by root, is the protected place)"
}
sign_configured() { jq -e '(.release // {}) | has("sign")' "$af" >/dev/null 2>&1; }
# sign_on_host_gate: the owner answer owner.signing (lib/gated_answers.py) is request when the project signs only on the owner's signing machine: a key that signs
# here (release sign-tag --key, release sign with release.sign.key) is refused (sign-on-host-off, exit 1) before any key file, terminal or tool is touched. Absent: no
# effect. Called only where the way is a key on this host; --request and --signature FILE never reach it
sign_on_host_gate() {
  sign_on_host_off || return 0
  refuse sign-on-host-off verb="release $verb"
}
# sign_on_host_off: owner.signing is request. The hints (ts_awaiting, ts_status, the plans of finish, the usage error of sign-tag) then offer no key that signs
# here, only --request and then --signature FILE
sign_on_host_off() { [ "$(jq -r '.owner.signing // empty' "$af" 2>/dev/null)" = request ]; }
# ts_sign_cmd HOT -> the command that signs the tag of VERSION, as a hint (HOT is " --hotfix" or empty): --key FILE; with owner.signing request, the request and then its signature
ts_sign_cmd() {
  if sign_on_host_off; then echo "qargi release sign-tag $VER$1 --request, then --signature FILE"; else echo "qargi release sign-tag $VER$1 --key FILE"; fi
}
# The release files are signed as one checksum list, LISTNAME (lib/release_sign.py list_text), in the asset worktree (else the repository); the open request of
# its signature made elsewhere is recorded in LISTREQ, and its files are written in LISTREQDIR (release sign --request)
LISTNAME=$PROJ-$VER.SHA256SUMS
LISTREQ=$DA_STATE/release/$PROJ-$VER.sign-request.json
LISTREQDIR=$DA_STATE/sign-requests/$PROJ-$VER-files
# The release asset worktree: `assets` builds the release files in a clean detached worktree of the tag, under the state directory, and records it
# in ASSETREC. While it is there at the tag, `sign` and `publish` take the files from it (relative names) instead of the repository.
ASSETREC=$DA_STATE/release/$PROJ-$VER.assets.json
ASSETWT=$DA_STATE/release-assets/$PROJ-$VER
# asset_wt: sets AWT to the recorded asset worktree of VER when it exists and is still at the tag (a note on stderr when the record is stale); else ''
asset_wt() {
  local p tc lack
  AWT=''
  [ -f "$ASSETREC" ] || return 0
  p=$(jq -r '.worktree // empty' "$ASSETREC" 2>/dev/null)
  tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || { lack=$(tag_lack); [ -z "$lack" ] || echo "note: the release asset worktree of $VER (${p:-none}) is not used: $lack" >&2; return 0; }
  if [ -n "$p" ] && [ -d "$p" ] && [ "$(git -C "$p" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null)" = "$tc" ]; then AWT=$p
  else echo "note: the release asset worktree of $VER (${p:-none}) is gone or no longer at the tag: ignored (qargi release assets $VER --recreate makes it again)" >&2; fi
}
# sign_root: the directory the release files are signed and published from: the asset worktree when there is one, else the repository
sign_root() { asset_wt; printf '%s' "${AWT:-$REPO}"; }
# The after-steps (release.after_steps; the answer lets a step be a string or an object, release_sign.py normalizes both): `finish` records them as pending
# in AFTERREC (one JSON file under the state, {schema: 2, steps: [{name, command, who, evidence_hint, state: pending|done, done_at, evidence}]}), prints them,
# and `step` marks one done. They are shown, never run. AFTER_LINES renders a list of steps as lines, the done ones first, the pending ones last.
AFTERREC=$DA_STATE/release/$PROJ-$VER.after.json
# shellcheck disable=SC2016  # a jq program
AFTER_LINES='def tail: (if .evidence_hint != "" then " [evidence needed: " + .evidence_hint + "]" else "" end);
  def line: if .state == "done" then "[done] " + .name + " (" + .who + ", " + .done_at + (if .evidence != "" then ", evidence: " + .evidence else "" end) + ")"
    elif .who == "owner" then "[pending] " + .name + " (owner): waits for the owner" + (if .command != "" then ": run " + .command else "" end) + tail
    else "[pending] " + .name + " (" + .who + ")" + (if .command != "" then ": " + .command else "" end) + tail end;
  (map(select(.state == "done")) + map(select(.state != "done")))[] | line'
# after_steps_new: the answer's steps as pending record steps, a JSON list on one line ([] when there are none)
after_steps_new() {
  local st
  # shellcheck disable=SC2016
  st=$(python3 -I "$RS" after-steps "$af" "$VER" 2>/dev/null | jq -c 'map({name, command, who, evidence_hint: .evidence, state: "pending", done_at: "", evidence: ""})' 2>/dev/null) || st=''
  [ -n "$st" ] || st='[]'
  echo "$st"
}
# after_rec_write JQ-ARGS...: the output of jq over those arguments becomes AFTERREC, under the record's lock (the flock pattern of reg_mark) and
# through a temporary file of its own name, so two `step` calls (or a `step` and `finish`) never share a temporary file, and the one that comes
# second reads what the first wrote (the file named among the arguments is read inside the lock). Fails when jq does.
after_rec_write() {
  mkdir -p "$(dirname "$AFTERREC")"
  (
    local tmp
    lock_open9 "$AFTERREC.lock"
    flock 9 || exit 1
    lock_ok 9 "$AFTERREC.lock"
    tmp=$(mktemp "$AFTERREC.XXXXXX") || exit 1
    if jq "$@" > "$tmp" && mv "$tmp" "$AFTERREC"; then exit 0; fi
    rm -f "$tmp"; exit 1
  )
}
after_steps_record() {
  local st
  st=$(after_steps_new)
  [ "$(jq 'length' <<<"$st")" -gt 0 ] || return 0
  after_rec_write -n --argjson s "$st" --arg p "$PROJ" --arg v "$VER" --arg t "$(now)" '{schema:2, project:$p, version:$v, at:$t, steps:$s}' || echo "note: could not write $AFTERREC" >&2
  jq -r "$AFTER_LINES" <<<"$st" | sed 's/^/after the release: /'
}
# after_steps_list: the steps for `release status`, one line each: those `finish` recorded in AFTERREC, with what `step` marked; when there is no (readable) record, the answer as it is now
after_steps_list() {
  local st
  if [ -f "$AFTERREC" ] && st=$(jq -c 'select(.schema == 2) | .steps' "$AFTERREC" 2>/dev/null) && [ -n "$st" ]; then :; else st=$(after_steps_new); fi
  jq -r "$AFTER_LINES" <<<"$st" 2>/dev/null || true
}
# sign_status: for a tag that exists in a project that signs its releases (and has no GitHub release yet), whether the signature of VER is recorded
# and still true, and the owner's signature of each signed file verifies now (release_sign.py check); if not, "awaiting signature" and either that the
# release is ready for signing or what stands in the way. Read-only.
# check_receipt -> CHKRCPT, a path for the receipt file of release_sign.py check (--receipt, a new file), in the verb's scratch directory (ftmp, removed at exit)
check_receipt() {
  [ -n "$ftmp" ] || ftmp=$(mktemp -d) || fail "could not make a temporary directory"
  CHKRCPT=$ftmp/check-receipt.json; rm -f "$CHKRCPT"
}
sign_status() {
  local tc s exp lack
  sign_configured || return 0
  tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || { lack=$(tag_lack); [ -z "$lack" ] || echo "signature: not checked: $lack"; return 0; }
  [ "${GHS:-}" != found ] || return 0
  python3 -I "$RS" config "$af" >/dev/null 2>&1 || { echo "warning: the release answers of $PROJ are not valid (qargi project validate $PROJ), so the signature of $VER was not checked"; return 0; }
  check_receipt
  if s=$(python3 -I "$RS" check --state "$SIGNREC" --repo "$(sign_root)" --af "$af" --commit "$tc" --tag-oid "$(g rev-parse -q --verify "refs/tags/$VER")" --receipt "$CHKRCPT"); then
    signers_warn "$(cat "$CHKRCPT" 2>/dev/null)"; echo "signature: $s"; return 0
  fi
  echo "awaiting signature: $s"
  if [ -f "$LISTREQ" ] && [ "$(jq -r '.used_at // empty' "$LISTREQ" 2>/dev/null)" = '' ]; then
    exp=$(jq -r '.expires // empty' "$LISTREQ" 2>/dev/null)
    if [[ $exp > $(date -u +%Y-%m-%dT%H:%M:%SZ) ]]; then
      echo "  a signature request of the list is open (payload sha256 $(jq -r '.payload_sha256' "$LISTREQ"), expires $exp, in $(jq -r '.dir' "$LISTREQ")): qargi release sign $VER --signature FILE takes the owner's signature of it"
    else echo "  the signature request of the list expired at $exp: qargi release sign $VER --request writes a new one"; fi
  fi
  sign_gate
  if [ -z "$SG_WHY" ]; then
    if sign_on_host_off; then echo "$VER is ready for signing: qargi release sign $VER --request, then --signature FILE"; else echo "$VER is ready for signing: qargi release sign $VER"; fi
  else echo "  not ready for signing: $SG_WHY"; fi
}
# sign_gate: sets SG_WHY to why the repository is not in a state to sign VER (empty when it is). The files are built from the tagged commit, so
# the repository's HEAD must be that commit, on master or detached (a develop, feature or other branch is refused) with no tracked file modified.
sign_gate() {
  local tc head br f lack
  SG_WHY=''
  tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || {
    lack=$(tag_lack)
    if [ -n "$lack" ]; then SG_WHY="$lack: the release files are signed from the tag, so nothing is signed"
    else SG_WHY="no tag $VER yet (qargi release finish $VER makes it): sign from the tag, after finish and before publish"; fi
    return 0; }
  asset_wt
  if [ -n "$AWT" ]; then   # the release files were built in the asset worktree of the tag (qargi release assets): the repository's own checkout is not involved
    if [ -n "$(git -C "$AWT" status --porcelain --untracked-files=no)" ]; then SG_WHY="tracked files of the asset worktree $AWT are modified: the release files must be built from the tag as it is"; return 0; fi
    f=$(python3 -I "$RS" covered --af "$af" --version "$VER" --root "$AWT" --repo "$REPO" --project "$PROJ" 2>&1 >/dev/null) \
      || SG_WHY="the list of the release files cannot be made in the asset worktree $AWT (${f#qargi: }): qargi release assets $VER builds the release files"
    return 0
  fi
  head=$(g rev-parse -q --verify 'HEAD^{commit}') || head=''
  br=$(g symbolic-ref -q --short HEAD) || br=''
  if [ "$head" != "$tc" ]; then
    SG_WHY="HEAD of $REPO is ${br:-detached} at ${head:0:7}, not the tag $VER (${tc:0:7}): git -C $REPO checkout --detach $VER, build the release files there, then sign"; return 0
  fi
  if [ -n "$br" ] && [ "$br" != master ]; then SG_WHY="$REPO is on branch $br: sign from master or a detached HEAD at the tag (git -C $REPO checkout --detach $VER)"; return 0; fi
  if [ -n "$(g status --porcelain --untracked-files=no)" ]; then SG_WHY="tracked files of $REPO are modified: the release files must be built from the tag as it is"; return 0; fi
  f=$(python3 -I "$RS" covered --af "$af" --version "$VER" --root "$REPO" --repo "$REPO" --project "$PROJ" 2>&1 >/dev/null) \
    || SG_WHY="the list of the release files cannot be made in $REPO (${f#qargi: }): build the release files first"
  return 0
}

# The documentation site of a release (lib/release_site.py holds the answers' checks; lib/site.py is the generator)
RSITE=$(dirname "$0")/release_site.py
SITE_SUBJECT="Site: built from release"   # the subject of the commit `site` makes, followed by the version: `status` finds it by it
# site_answers -> SITE_ON (true|false), SITE_BR, SITE_CONF, SITE_PAGES; fails when the site answers are not valid
site_answers() {
  local line
  line=$(python3 -I "$RSITE" config "$af") || return 1
  IFS=$'\t' read -r SITE_ON SITE_BR SITE_CONF SITE_PAGES <<<"$line"
}
# dest_spell URL -> URL as the approval of a push shows it and stores it for the eye: the push address as git gives it, with its credentials left out (what binds the
# approval is the fingerprint of the addresses as git gives them, SD_FP, since this spelling leaves parts out). The account of an
# ssh address (ssh://, git+ssh://, ssh+git://, and the scp form user@host:path, which is left as it is) is kept, without a password: two users on one host are two
# repositories. The user part of any other URL with a scheme is left out whole (a token can be the user or the password), and a query string is replaced by ?REDACTED
# (it can hold an access token) and a fragment dropped. Nothing else is changed, so /x/site and /x/site.git, or an address and the same with a trailing /, are two
# destinations (url_key, the spelling of the ref journal, makes one of each pair; it names a repository, not where a push goes).
dest_spell() {
  local u=$1 s r h p q='' user host
  case $u in
    *://*)
      s=${u%%://*} r=${u#*://}; h=${r%%/*}; p=${r#"$h"}
      case $h in *\?*) h=${h%%\?*} q='?REDACTED';; esac
      case $p in *\?*) p=${p%%\?*} q='?REDACTED';; esac
      p=${p%%#*}
      if [[ $h == *@* ]]; then
        user=${h%@*} host=${h##*@}
        case ${s,,} in ssh|git+ssh|ssh+git) h=${user%%:*}@$host;; *) h=$host;; esac
      fi
      printf '%s://%s%s%s\n' "$s" "$h" "$p" "$q";;
    *) printf '%s\n' "$u";;
  esac
}
# site_dest -> SD_PUSH (true when the repository has an origin remote, else false), SD_RAW (the addresses a push to origin goes to, as git gives them, credentials included: for
# the questions put to them, never printed), SD_DEST (the same addresses spelled by dest_spell, sorted, the one address once, as a JSON array; empty without an origin) and
# SD_SHOW (SD_DEST for the eye: each address quoted as the shell quotes it). They are the push addresses (git remote get-url --push --all: remote.origin.pushurl,
# url.X.pushInsteadOf and a second remote.origin.url all count), not the fetch address, because that is where the push goes. SD_DEST is in the token of release site and of
# the cut, kept in the record of the cut (site_dest), compared again when the step runs and read again right before the push (site_dest_held), so a site branch that is
# pushed (or not), the branch and the destination are the ones the owner saw. SD_DEST is what the plan shows; what binds and is compared is SD_FP: sha256: and the
# digest of the push addresses exactly as git gives them (sorted, the one address once, credentials included, of which the digest shows nothing; empty without an
# origin), since SD_DEST leaves parts out, so two addresses that differ only in a query string or after a # read alike there. SD_LINE is SD_DEST and SD_FP, the line
# of a plan token; the record of the cut keeps SD_FP as site_dest_fp and push_dest_fp, the record of a finish as ctx.dest_fp. It dies (exit 1) when a push address
# is not valid UTF-8, which SD_DEST could not hold exactly.
site_dest() { site_dest_read || fail "$SD_ERR"; }
# site_dest_read -> what site_dest sets, returning 1 with SD_ERR (the reason, nothing else set but SD_PUSH and SD_RAW) when a push address is not valid UTF-8, for a caller
# that has made something of its own before the push (release finish: its tag and record) and must undo it before it ends
site_dest_read() {
  local u
  SD_PUSH=false SD_DEST='' SD_SHOW='' SD_RAW=() SD_ERR='' SD_FP='' SD_LINE=''
  g remote get-url origin >/dev/null 2>&1 || return 0
  SD_PUSH=true
  mapfile -t SD_RAW < <(g remote get-url --push --all origin 2>/dev/null)
  # jq reads bytes that are not UTF-8 as U+FFFD, so two such addresses would read alike in SD_DEST: one that does not come back as it went in is refused, before a plan or an apply
  for u in ${SD_RAW[@]+"${SD_RAW[@]}"}; do
    if [ "$(printf '%s' "$u" | jq -Rrj .)" != "$u" ]; then
      SD_ERR="a push address of origin is not valid UTF-8, so it cannot be bound to the approval of a push to origin (the plan and its token would read it as they read an address that differs from it only in those bytes): nothing was pushed. Give origin push addresses that are valid UTF-8 (git -C $REPO remote get-url --push --all origin lists them)"
      return 1
    fi
  done
  SD_DEST=$(for u in ${SD_RAW[@]+"${SD_RAW[@]}"}; do dest_spell "$u"; done | LC_ALL=C sort -u | jq -R . | jq -sc .)
  SD_SHOW=$(jq -r 'map(@sh) | join(" ")' <<<"$SD_DEST")
  SD_FP=sha256:$(for u in ${SD_RAW[@]+"${SD_RAW[@]}"}; do printf '%s\n' "$u"; done | LC_ALL=C sort -u | sha256sum | cut -c1-64)
  SD_LINE="$SD_DEST $SD_FP"
}
# dest_show JSON -> a destination kept as SD_DEST is (a JSON array of addresses), for the eye as SD_SHOW is; the text itself when it is not such an array
dest_show() { jq -r 'if type == "array" then map(@sh) | join(" ") else tostring end' <<<"$1" 2>/dev/null || printf '%s\n' "$1"; }
# dest_alike BOUND NOW -> for a message that says a push goes elsewhere than BOUND: when BOUND and NOW (JSON arrays as SD_DEST spells them) read alike, a note that an
# address differs in a part the plan does not show; nothing when they read differently
dest_alike() { [ "$1" != "$2" ] || printf ' (which reads as the approved addresses: an address differs from them in a part that is not shown, a credential, a query string or what follows a #)'; }
# site_dest_held BOUND_PUSH BOUND_DEST BOUND_FP NEW: the push of the site branch goes to origin by its name, so origin is read again right before it (and before the question to origin
# that precedes it): when origin is gone, or a push to it goes to other addresses than the approval covered (SD_PUSH, SD_DEST and SD_FP of the gate; SD_FP is compared), nothing is pushed, the commit NEW
# stays on the local site branch, the verb says so and exits 1 (the site step stays pending). Returns 0 when origin is as approved.
site_dest_held() {
  site_dest
  [ "$SD_PUSH" != "$1" ] || [ "$SD_FP" != "$3" ] || return 0
  if [ "$1" = true ] && [ "$SD_PUSH" != true ]; then
    echo "qargi: the approval covered the push of $SITE_BR to origin at $(dest_show "$2"), and the repository has no origin remote now: nothing was pushed, and the site step is not done" >&2
  elif [ "$1" = true ]; then
    echo "qargi: the approval covered the push of $SITE_BR to origin at $(dest_show "$2"), and a push to origin goes to $SD_SHOW$(dest_alike "$2" "$SD_DEST") now: nothing was pushed, and the site step is not done" >&2
  else
    echo "qargi: the approval covered a site of $VER that is not pushed (the repository had no origin remote), and origin exists now: nothing was pushed, and the site step is not done" >&2
  fi
  if [ -n "$CUT" ]; then echo "the site commit ${4:0:7} is on the local $SITE_BR: with origin as the cut approved it, run qargi release site $VER --plan $PLAN_ARG again (it pushes that commit)" >&2
  else echo "the site commit ${4:0:7} is on the local $SITE_BR: run qargi release site $VER again for a plan of the push to origin as it is now, and its own approval" >&2; fi
  exit 1
}
# push_outcome OUT REF OLD NEW -> PS_STATE, PS_OLD, PS_NEW and PS_WHY: what the push whose --porcelain output is OUT reported for REF, read whatever the push's exit
# status. The report has one section for each push address of origin ("To ADDRESS" first); a push to several is several: each section is that address's own outcome,
# and no journal line, which names one repository, can stand for them all (whether every one took the push is git's exit status). Of one address: updated (OLD..NEW,
# OLD...NEW for a forced update, a ref it created or deleted), with the old value from the summary (none for a created ref; the caller's OLD for a deletion, whose
# summary names none) and the new one from FROM when the caller pushed an object named in full, else NEW, the object the caller held the named source ref at while
# git pushed it (an abbreviation is OLD or NEW in full when it is their prefix, else the object of this repository it names); unchanged (=: origin had it, nothing
# moved); rejected (!); unknown when the report has no line for REF or a value cannot be told in full.
push_outcome() {
  local line flag spec sum from to a b n
  PS_STATE=unknown PS_OLD='' PS_NEW='' PS_WHY="the push reported nothing for $2"
  n=$(grep -c '^To ' <<<"$1")
  if [ "$n" -gt 1 ]; then PS_STATE=several PS_WHY="the push went to $n push addresses of origin, and a journal line names one repository"; return 0; fi
  while IFS= read -r line; do
    case $line in *$'\t'*$'\t'*) ;; *) continue;; esac
    flag=${line%%$'\t'*} spec=${line#*$'\t'}; sum=${spec#*$'\t'} spec=${spec%%$'\t'*}
    to=${spec##*:} from=${spec%:*}
    [ "$to" = "$2" ] || continue
    case $flag in
      ' '|'+') sum=${sum%% *}; a=${sum%%..*} b=${sum##*..}
               PS_OLD=$(push_full "$a" "$3") PS_NEW=$(push_full "$b" "$4")
               if [[ $from =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]] && [[ $from == "$b"* ]]; then PS_NEW=$from; fi;;
      '*') if [[ $from =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]]; then PS_NEW=$from; else PS_NEW=$4; fi;;
      '-') PS_OLD=$3
           if [ -n "$PS_OLD" ]; then PS_STATE=updated PS_WHY=''; else PS_WHY="the push deleted $2 and named no old value"; fi
           return 0;;
      '=') PS_STATE=unchanged PS_OLD=$4 PS_NEW=$4 PS_WHY="origin had $2 at that value already"; return 0;;
      '!') PS_STATE=rejected PS_WHY="origin rejected $2 ($sum)"; return 0;;
      *) PS_WHY="the push reported $2 as '$flag $sum'"; return 0;;
    esac
    if [ -z "$PS_NEW" ] || { [ "$flag" != '*' ] && [ -z "$PS_OLD" ]; }; then PS_WHY="the push reported $2 as '$sum', which does not name its objects in full here"; return 0; fi
    PS_STATE=updated PS_WHY=''; return 0
  done <<<"$1"
  return 0
}
# push_full ABBREV FULL -> FULL when ABBREV is its prefix, else the object of this repository that ABBREV names, else nothing
push_full() {
  [ -n "$1" ] || return 0
  if [ -n "$2" ] && [[ $2 == "$1"* ]]; then printf '%s\n' "$2"; return 0; fi
  g rev-parse -q --verify "$1^{object}" 2>/dev/null || true
}
# push_journal_url ADDRESS... -> PJ_URL: the key (url_key) of origin's fetch address, which the journal line of a push names, read right before the push with the push
# addresses it goes to (ADDRESS..., read for the check before it), never after it. Empty, with PJ_WHY, when such a line would not stand for the repository the push went
# to: origin has several push addresses, its push address is not its fetch address (compared as git gives them, byte for byte: the key drops .git, a trailing / and
# credentials, so /x/docs and /x/docs.git, two repositories, have one key), or the fetch address carries a query string (which the line does not keep).
push_journal_url() {
  local f
  PJ_URL='' PJ_WHY=''
  f=$(g remote get-url origin 2>/dev/null) || f=''
  if [ $# != 1 ] || [ -z "$f" ]; then PJ_WHY="origin has $# push addresses, and a journal line names one repository"
  elif [[ $f == *\?* ]]; then PJ_WHY="origin's fetch address carries a query string, which a journal line does not keep"
  elif [ "$1" != "$f" ]; then PJ_WHY="origin's push address is not its fetch address, which a journal line names, so the line would not stand for the repository the push went to"
  else PJ_URL=$(url_key "$f"); fi
}
# push_receipt OUT REF OLD NEW -> the receipt of REF, as JSON {state, old, new, url, why}: push_outcome, with url PJ_URL for a move; a move no journal line can stand
# for (PJ_URL empty) is unjournaled, with PJ_WHY. A finish keeps its receipts in its intent record before it journals anything.
push_receipt() {
  local st w
  push_outcome "$@"; st=$PS_STATE w=$PS_WHY
  if [ "$st" = updated ] && [ -z "$PJ_URL" ]; then st=unjournaled w=$PJ_WHY; fi
  jq -nc --arg s "$st" --arg o "$PS_OLD" --arg n "$PS_NEW" --arg u "$PJ_URL" --arg w "$w" '{state:$s, old:$o, new:$n, url:(if $s == "updated" then $u else "" end), why:$w}'
}
# receipts_journal KEY VERB -> a journal line for each ref of the finish's intent record whose receipt is a move its push reported (updated): from the reported values,
# naming the repository the receipt names. The others are said and get none: unknown (the finish was cut off before it kept the report of its push, so no move was
# observed: a resume journals only what a receipt holds), unjournaled or several (no line can stand for the repository the push went to), rejected; unchanged needs none.
receipts_journal() {
  local f ref st o n u w
  f=$(intent_file "$1")
  while IFS=$'\x1f' read -r ref st o n u w; do
    case $st in
      updated) journal_line "$REPO" "$ref" "$o" "$n" "$2" "$u" '';;
      unchanged) ;;
      unknown) echo "qargi: warning: the push of $ref is not journaled: this finish kept no report of it (it was cut off before it read the report of its push), and a journal line is written only for a move a push reported; a run prepared before it will not verify" >&2;;
      *) echo "qargi: warning: the push of $ref is not journaled ($w): a run prepared before it will not verify" >&2;;
    esac
  done < <(jq -r '.refs[] | [.ref, (.receipt.state // "unknown"), (.receipt.old // ""), (.receipt.new // ""), (.receipt.url // ""), (.receipt.why // "")] | join("\u001f")' "$f")
}
# finish_dests_have KEY ADDRESS... -> 0 when every push address of origin (ADDRESS..., which the caller compared with the ones the interrupted finish's plan covered)
# holds each ref of the finish's record at the value the finish pushed, each address asked live on its own (git ls-remote, at most QARGI_REMOTE_TIMEOUT seconds).
# The question of the resume (intent_probe) went to origin's fetch address, whose answer does not show that the push reached every push address. An address that is
# origin's fetch address exactly is asked through origin by its name, so the settings of remote origin (remote.origin.*: a proxy, an upload-pack program) apply to
# the question as they do to the push; any other address is asked by itself, without them, and FD_NOTE names those addresses for the plan (empty when there are none).
# 1, with FD_WHY, when such an address cannot be asked as it is (url.*.insteadOf rewrites it for a question), an address does not answer, or one lacks a ref.
FD_NOTE=''
finish_dests_have() {
  local f d to out rc ref new got fa q how
  f=$(intent_file "$1"); shift; FD_WHY='' FD_NOTE=''
  fa=$(g remote get-url origin 2>/dev/null) || fa=''
  for d in "$@"; do
    if [ -n "$fa" ] && [ "$d" = "$fa" ]; then q=origin how=''
    else
      to=$(g ls-remote --get-url "$d" 2>/dev/null) || to=''
      [ "$to" = "$d" ] || { FD_WHY="the push address $(dest_spell "$d") cannot be asked as it is (url.*.insteadOf rewrites it for a question)"; return 1; }
      q=$d how=' (asked by its address: the settings of remote origin do not apply to it)'
      FD_NOTE+="${FD_NOTE:+ }$(dest_spell "$d" | jq -Rr @sh)"
    fi
    rc=0
    # shellcheck disable=SC2046  # the refs of the record are words
    out=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote "$q" $(jq -r '.refs[].ref' "$f") 2>&1 </dev/null) || rc=$?
    [ "$rc" = 0 ] || { FD_WHY="the push address $(dest_spell "$d") could not be asked$how"; return 1; }
    while IFS='|' read -r ref new; do
      got=$(awk -v r="$ref" '$2 == r {print $1; exit}' <<<"$out")
      [ "$got" = "$new" ] || { FD_WHY="the push address $(dest_spell "$d") has $ref at ${got:-nothing}, not at ${new:0:12}$how"; return 1; }
    done < <(jq -r '.refs[] | "\(.ref)|\(.new)"' "$f")
  done
}
# push_hold REF SHA -> 0 with REF held at SHA until push_unhold: a ref transaction of git update-ref that only verifies REF at SHA is prepared and left open, so git holds
# the ref's lock and no other process moves it while git pushes it by its name (the release branch with -u, the tag of a release: the names a pre-push hook and the
# upstream setting see, as before). The push then sends SHA, and its report is read against it (push_outcome). 1, with nothing held, when REF is not at SHA now or its
# lock is taken; PH_LOCK is then REF's lock file when it is there (another git process holds it, or a hold that was killed left it), else empty. A run that ends
# while holding it releases it: git aborts an open transaction when its input closes. The answers of git are read from its standard
# output alone: its standard error (a trace that GIT_TRACE sends there, say) stays the verb's, for diagnostics, and is never read as an answer.
PH_PID='' PH_IN='' PH_OUT='' PH_REF='' PH_HELD='' PH_LOCK=''
push_hold() {
  local a='' b=''
  PH_REF=$1 PH_HELD='' PH_LOCK=''
  coproc PUSH_HOLD { exec git -C "$REPO" update-ref --stdin; }
  PH_PID=$PUSH_HOLD_PID PH_OUT=${PUSH_HOLD[0]} PH_IN=${PUSH_HOLD[1]}
  { printf 'start\nverify %s %s\nprepare\n' "$1" "$2" 1>&"$PH_IN"; } 2>/dev/null   # a git that ended already: the reads below see the end
  IFS= read -r a <&"$PH_OUT"; IFS= read -r b <&"$PH_OUT"
  if [ "$a/$b" = "start: ok/prepare: ok" ]; then PH_HELD=1; return 0; fi
  push_unhold
  PH_LOCK=$(ref_lock_path "$1"); [ -n "$PH_LOCK" ] && [ -e "$PH_LOCK" ] || PH_LOCK=''
  return 1
}
# push_unhold -> ends the transaction of push_hold (abort: it changed nothing) and waits for it; nothing when none is open. A hold whose git ended otherwise (killed)
# cannot have removed the ref's lock file: when it is there, the verb says so, naming the file and the safe step (ref_lock_step), as the hold of the site branch does
push_unhold() {
  local rc=0 lk
  [ -n "$PH_PID" ] || return 0
  ( printf 'abort\n' 1>&"$PH_IN" ) 2>/dev/null   # a subshell: a git that ended leaves a pipe with no reader
  { exec {PH_IN}>&- {PH_OUT}<&-; } 2>/dev/null
  wait "$PH_PID" 2>/dev/null || rc=$?
  if [ "$rc" != 0 ] && [ -n "$PH_HELD" ]; then
    lk=$(ref_lock_path "$PH_REF")
    if [ -n "$lk" ] && [ -e "$lk" ]; then
      echo "qargi: warning: the hold of ${PH_REF#refs/*/} ended abnormally and left its lock file $(lock_q "$lk") (git update-ref, process $PH_PID, status $rc): no git command can move ${PH_REF#refs/*/} until it is removed. $(ref_lock_step "$lk")" >&2
    fi
  fi
  PH_PID='' PH_IN='' PH_OUT='' PH_HELD=''
}
# ref_lock_path REF -> the lock file git takes for REF (REF.lock in the common git directory), as an absolute path
ref_lock_path() { g rev-parse --path-format=absolute --git-path "$1.lock" 2>/dev/null; }
# lock_q FILE -> FILE quoted as the shell quotes it, for a message that names it
lock_q() { jq -rn --arg l "$1" '$l | @sh'; }
# ref_lock_step FILE -> the safe step for a lock file that no hold of this run holds: another git writer may hold that path by now, so every git command that writes to the
# repository is stopped first, and the file is removed only then and only if it is still there. The verb never removes a lock file itself.
ref_lock_step() { printf 'Stop every git command that writes to %s; then, if the lock file is still there, remove it (rm -- %s)' "$REPO" "$(lock_q "$1")"; }
# ref_lock_check REF COMMAND -> nothing when REF has no lock file. Else it ends the verb (exit 1) before anything is changed, naming the lock file and the safe step: a git
# command running in the repository holds it, or one that was killed left it (the hold of a release push or finish, which keeps no record of its holder, say).
# COMMAND is the verb to run again once it is gone.
ref_lock_check() {
  local lk
  lk=$(ref_lock_path "$1"); [ -n "$lk" ] && [ -e "$lk" ] || return 0
  fail "${1#refs/*/} is locked by $(lock_q "$lk"): a git command running in $REPO holds it, or one that was killed left it (a release push or finish cut off while it held ${1#refs/*/}, say). Nothing was changed, and the lock file is left as it is. $(ref_lock_step "$lk"), and run $2 again"
}
# push_dest_held BOUND FP WHAT -> 0 when a push to origin goes where the plan of the verb showed it (BOUND: SD_DEST as site_dest spelled it for the token, or as the cut
# recorded it, for the messages; FP: its SD_FP, which is compared; both empty when the repository had no origin). The push of release push, of finish and the deletion of the released branch go to origin by its name, so origin
# is read again right before each (site_dest): when it is gone, was added, or a push to it goes to other addresses, it says so (WHAT names the push) and returns 1, and
# the caller pushes nothing. It dies (exit 1) on a push address that is not valid UTF-8, as site_dest does.
push_dest_held() {
  site_dest_read || { echo "qargi: $SD_ERR" >&2; return 1; }   # returned to the caller, which undoes what it made for the push
  [ "$SD_FP" != "$2" ] || return 0
  if [ -z "$2" ]; then echo "qargi: the plan covered no push of $3 (the repository had no origin remote), and origin exists now: nothing was pushed" >&2
  elif [ "$SD_PUSH" != true ]; then echo "qargi: the plan covered the push of $3 to origin at $(dest_show "$1"), and the repository has no origin remote now: nothing was pushed" >&2
  else echo "qargi: the plan covered the push of $3 to origin at $(dest_show "$1"), and a push to origin goes to $SD_SHOW$(dest_alike "$1" "$SD_DEST") now: nothing was pushed" >&2; fi
  return 1
}
# site_later -> SL_CUR (the release that site.json records on the site branch, or on origin's site branch as the last fetch or push left it, when that is a version later than VER
# by version order; else empty) and SL_AT (where: the branch, or origin/BRANCH). The site of VER built on that branch would replace the site of the later release. Read-only; origin
# is not asked.
site_later() {
  local ref v
  SL_CUR='' SL_AT=''
  for ref in "refs/heads/$SITE_BR" "refs/remotes/origin/$SITE_BR"; do
    g rev-parse -q --verify "$ref^{commit}" >/dev/null || continue
    v=$(g show "$ref:$SITE_CONF" 2>/dev/null | jq -r 'if type == "object" and (.release | type) == "string" then .release else empty end' 2>/dev/null) || continue
    [[ $v =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] && [ "$v" != "$VER" ] || continue
    [ "$(printf '%s\n%s\n' "$VER" "$v" | sort -V | tail -n 1)" = "$v" ] || continue
    SL_CUR=$v SL_AT=${ref#refs/heads/}; SL_AT=${SL_AT#refs/remotes/}
    return 0
  done
  return 0
}
# site_status: when site.enabled is true, one line saying whether the site of VER is built on the site branch and whether origin has it. Pushed means what the site step means
# by it (site_remote_has): every address a push to origin goes to has the build, each asked live, not the fetch address, so a push that reached only some of them is not called
# pushed, and the line names the address that lacks it. Read-only: an address that cannot be read or asked is named (origin not checked), and the build is not called pushed.
site_status() {
  local c res sp rwhy lack
  site_answers 2>/dev/null && [ "$SITE_ON" = true ] || return 0
  branch_exists "$SITE_BR" || { echo "site: not built for $VER (no local branch $SITE_BR)"; return 0; }
  c=$(g log -1 --format=%H --grep="^$SITE_SUBJECT ${VER//./\\.}\$" "refs/heads/$SITE_BR" --)
  [ -n "$c" ] || { echo "site: not built for $VER"; return 0; }
  # in a subshell: site_dest ends the process on a push address that is not valid UTF-8, which a status only reports
  res=$(site_remote_has "$c" >/dev/null 2>&1; printf '%s\037%s\037%s' "$SP" "$RWHY" "$SP_LACK") || res=''
  IFS=$'\037' read -r sp rwhy lack <<<"$res"
  case $sp in
    yes) echo "site: pushed";;
    none) echo "site: built at ${c:0:7}, not pushed (no origin remote)";;
    no) if [ -n "$lack" ]; then echo "site: built at ${c:0:7}, not pushed ($lack)"
        else echo "site: built at ${c:0:7}, not pushed (origin not checked: ${rwhy:-no push address was asked})"; fi;;
    *) echo "site: built at ${c:0:7}, not pushed (origin not checked: a push address of origin cannot be read)";;
  esac
}
# site_remote_has COMMIT -> SP: yes when every address a push to origin goes to (site_dest: SD_RAW) has COMMIT on the site branch (at it, or past it with that tip here), no
# when one of them lacks it or did not answer (RWHY then says which address, as dest_spell shows it, and why: the push is then tried), none when the repository has no origin.
# Each push address is asked live (git ls-remote, at most QARGI_REMOTE_TIMEOUT seconds, 10 by default) through a remote that only that command knows, defined in the
# environment of a subshell (GIT_CONFIG_COUNT, set with export, a builtin), so the address and its credentials are in no process's argument list. The fetch address is not
# asked: the push need not have gone there. git gives the push addresses already rewritten (pushInsteadOf, or insteadOf for a pushurl), and reading that remote it applies
# url.X.insteadOf to the address once more, where the push does not: when that gives another address (git ls-remote --get-url, which asks nothing), the address is not
# asked (RWHY says so) and SP is no, so the approved push is tried in place of a question put to a repository the push does not go to. SP_LACK, when an address answered
# and lacks COMMIT, names that address and what it has (for release status).
site_remote_has() {
  local u d name n out rc tip asked to
  SP=no RWHY='' SP_LACK=''
  site_dest
  [ "$SD_PUSH" = true ] || { SP=none; return 0; }
  command -v timeout >/dev/null 2>&1 || { RWHY="no timeout command to bound the check"; return 0; }
  [ "${#SD_RAW[@]}" -gt 0 ] || { RWHY="origin has no push address"; return 0; }
  n=${GIT_CONFIG_COUNT:-0}; [[ $n =~ ^[0-9]+$ ]] || n=0
  name=qargi-site-dest-$$
  for u in "${SD_RAW[@]}"; do
    d=$(dest_spell "$u")
    asked=$(export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=$((n + 1)) "GIT_CONFIG_KEY_$n=remote.$name.url" "GIT_CONFIG_VALUE_$n=$u"
            git -C "$REPO" ls-remote --get-url "$name" 2>/dev/null </dev/null) || asked=''
    if [ "$asked" != "$u" ]; then
      # the address of the question is named as dest_spell spells it, never as git gives it: an insteadOf rule can put credentials in it
      to=${asked:+$(dest_spell "$asked")}
      RWHY="the push address $d was not asked: url.*.insteadOf rewrites it once more for a question (to ${to:-an address git did not give}), which the push does not"
      return 0
    fi
    out=$(export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=$((n + 1)) "GIT_CONFIG_KEY_$n=remote.$name.url" "GIT_CONFIG_VALUE_$n=$u"
          timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote "$name" "refs/heads/$SITE_BR" 2>&1 </dev/null) && rc=0 || rc=$?
    out=${out//"$u"/"$d"}
    if [ "$rc" = 124 ]; then RWHY="no answer from the push address $d within ${QARGI_REMOTE_TIMEOUT:-10}s"; return 0; fi
    if [ "$rc" != 0 ]; then RWHY="the push address $d: $(printf '%s' "$out" | grep -v '^[[:space:]]*$' | head -1 | cut -c1-120)"; return 0; fi
    tip=$(printf '%s\n' "$out" | awk -v r="refs/heads/$SITE_BR" '$2 == r {print $1; exit}')
    [ -n "$tip" ] || { SP_LACK="the push address $d has no $SITE_BR"; return 0; }
    if [ "$tip" != "$1" ] && ! { g cat-file -e "$tip^{commit}" 2>/dev/null && g merge-base --is-ancestor "$1" "$tip"; }; then
      if g cat-file -e "$tip^{commit}" 2>/dev/null; then SP_LACK="the push address $d has $SITE_BR at ${tip:0:7}, which does not hold ${1:0:7}"
      else SP_LACK="the push address $d has $SITE_BR at ${tip:0:7}, which is not fetched"; fi
      return 0
    fi
  done
  SP=yes
}
# site_record_done -> records the site step done in the cut (cut_done), for the two ends that made no push: the build was there already, or the repository has no origin. A cut that
# approved the push of the site branch (site_push true) is not recorded done without that push. Under the cut the step stays pending and the verb exits 1 (cut_site_why refuses
# that before the build; this is the same rule for an origin that went away after it). A `release site` of its own plan, made and approved with no origin, keeps its local-only
# result and exits 0, says that the site step of that cut stays pending, and records nothing in the cut. Otherwise a `release site` of its own plan records it only for the site
# branch and the push addresses (none) the cut's record names (cut_site_held).
site_record_done() {
  if [ "$(cut_get '.site_push // false')" = true ] && ! g remote get-url origin >/dev/null 2>&1; then
    if [ -n "$CUT" ]; then
      echo "qargi: the cut approved the push of $SITE_BR to origin, and the repository has no origin remote now: the site step is not recorded done. Add origin again and run it again with the cut's token: qargi release site $VER --plan $PLAN_ARG" >&2
      exit 1
    fi
    echo "the cut $(cut_get .token) of $VER approved the push of $SITE_BR to origin, and this build pushed nothing: the site step of the cut stays pending (with origin as the cut approved it, qargi release site $VER --plan $(cut_get .token) pushes it)"
    return 0
  fi
  [ -n "$CUT" ] || cut_site_held build '' '' || return 0   # the build made no push: its destination is none
  cut_done site "" "$tc"
}
# cut_site_held WHAT DEST FP -> 0 when a `release site` of its own plan may record the site step of the recorded cut for the build or the push it made (WHAT: build or push): the cut
# has a site step, and its record names exactly the site branch this run built (site_branch is SITE_BR, compared as cut_site_why compares it) and exactly the push addresses of
# the operation that completed (DEST, spelled as SD_DEST is, and FP, its SD_FP, which the record's site_dest_fp must be too: the destination checked right before the push, or none for a build that pushed nothing). Origin is not read
# again: it may have changed since the push. So a record without site_dest (a cut approved with no origin, or one that kept only site_origin) is not completed by a push to
# origin, a cut that approved the push of the site branch is not completed by a push elsewhere, and never by a build that pushed nothing.
# Otherwise it says that the site step of the cut stays pending and returns 1; with no cut recorded, or a cut without a site step, it returns 1 and says nothing (there is no step
# to record). Under the cut, step_gate (cut_site_why) compared both before anything was built, and site_dest_held right before the push.
cut_site_held() {
  local rb rd rfp sp tk dest=$2 fp=$3 show
  [ -f "$CUTREC" ] && jq -e '.steps | index("site") != null' "$CUTREC" >/dev/null 2>&1 || return 1
  sp=$(cut_get '.site_push // false') tk=$(cut_get .token)
  rb=$(cut_get '.site_branch // empty')
  if [ "$rb" != "$SITE_BR" ]; then
    if [ "$sp" = true ]; then echo "the cut $tk of $VER approved the push of ${rb:-a site branch its record does not name} to origin, and this $1 was of $SITE_BR: the site step of the cut stays pending"
    else echo "the cut $tk of $VER recorded ${rb:-no site branch} as its site branch, and this $1 was of $SITE_BR: the site step of the cut stays pending"; fi
    return 1
  fi
  rd=$(jq -c 'if (.site_dest | type) == "array" then .site_dest else empty end' "$CUTREC" 2>/dev/null); rfp=$(cut_get '.site_dest_fp // empty')
  # the completed operation decides: a build that pushed nothing never completes a cut that approved the push, whatever origin is now (site_record_done asked
  # origin after the build, and origin may have come back in between)
  if [ "$1" = build ] && [ "$sp" = true ]; then
    echo "the cut $tk of $VER approved the push of $SITE_BR to origin, and this build pushed nothing: the site step of the cut stays pending"
    return 1
  fi
  [ "$rd" != "$dest" ] || [ "$rfp" != "$fp" ] || return 0
  show=$(dest_show "$dest")
  if [ -n "$rd" ] && [ -n "$dest" ] && [ -z "$rfp" ]; then
    echo "the cut $tk of $VER approved the push of $SITE_BR to origin, and its record names the push addresses only as its plan showed them (site_dest), not their fingerprint (site_dest_fp), so this push to $show does not complete it: the site step of the cut stays pending"
  elif [ -n "$rd" ] && [ -n "$dest" ]; then
    echo "the cut $tk of $VER approved the push of $SITE_BR to origin at $(dest_show "$rd"), and this push went to $show$(dest_alike "$rd" "$dest"): the site step of the cut stays pending"
  elif [ -n "$rd" ]; then
    echo "the cut $tk of $VER recorded the push of $SITE_BR to origin at $(dest_show "$rd"), and this $1 pushed nothing (the repository has no origin remote): the site step of the cut stays pending"
  elif [ "$sp" = true ]; then
    echo "the cut $tk of $VER approved the push of $SITE_BR to origin, and its record does not name the push addresses that approval covered (site_dest), so this push to $show does not complete it: the site step of the cut stays pending"
  else
    echo "the cut $tk of $VER was approved with no origin (its record names no push addresses), and this push went to $show: the site step of the cut stays pending"
  fi
  return 1
}
# cut_site_recordable -> 0 when a `release site` of its own plan that finds the site branch the build of VER already, in a repository with no origin, may record the
# site step of the recorded cut without building or pushing anything (mode record): the step is pending, and the cut, approved with no origin (site_push not true), names this
# site branch and no push addresses. It is the retry of a run of its own plan that built the site and stopped before it recorded the step. Read-only.
cut_site_recordable() {
  [ -f "$CUTREC" ] && jq -e --arg b "$SITE_BR" '(.steps | index("site") != null) and (.done.site == null) and ((.site_push // false) != true) and (.site_branch == $b) and ((.site_dest | type) != "array")' "$CUTREC" >/dev/null 2>&1
}
# site_head_hold S0 -> 0 with the site branch held at S0 until site_head_release: a ref transaction of git update-ref that only verifies refs/heads/SITE_BR at S0 is
# prepared and left open, so git holds the ref's lock and no other run moves the branch meanwhile (its update-ref fails, as a racing `release site` does on the
# moved branch). 1, with nothing held, when the branch is not at S0 now or the transaction could not be prepared. A run that ends while holding it releases
# it: git aborts an open transaction when its input closes. Its answers are read from its standard output alone (its standard error, a trace say, stays the verb's).
# git is the coproc itself (exec), so SH_PID is its process; while it holds the branch, the hold record
# (site_holder, one for each lock file) names that process, its start time and the lock file, so a later run can tell a lock it left (killed, it cannot remove it) from
# one a live process holds. SH_REC is the record this hold wrote, the one its release may remove. A record that a killed hold left stays until the next hold of the
# branch replaces it: the new record is written beside it and renamed over it, and when it cannot be written the old one is removed, so a record never names a
# hold that is not the last one.
SH_PID='' SH_IN='' SH_OUT='' SH_REC=''
site_head_hold() {
  local a='' b=''
  coproc SITE_HOLD { exec git -C "$REPO" update-ref --stdin; }
  SH_PID=$SITE_HOLD_PID SH_OUT=${SITE_HOLD[0]} SH_IN=${SITE_HOLD[1]}
  { printf 'start\nverify refs/heads/%s %s\nprepare\n' "$SITE_BR" "$1" 1>&"$SH_IN"; } 2>/dev/null   # a git that ended already: the reads below see the end
  IFS= read -r a <&"$SH_OUT"; IFS= read -r b <&"$SH_OUT"
  if [ "$a/$b" = "start: ok/prepare: ok" ]; then
    SH_REC=$(site_holder)
    if ! jq -n --argjson p "$SH_PID" --arg s "$(proc_start "$SH_PID")" --arg l "$(site_lock_path)" --arg b "$SITE_BR" '{pid: $p, start: $s, lock: $l, branch: $b}' > "$SH_REC.tmp" 2>/dev/null \
       || ! mv -f "$SH_REC.tmp" "$SH_REC" 2>/dev/null; then
      rm -f "$SH_REC.tmp" "$SH_REC"; SH_REC=''
    fi
    return 0
  fi
  site_head_release
  return 1
}
# site_holder -> the hold record of the site branch's lock file, in the lead's state: one file for each lock file (its name has a digest of the lock file's path), so
# the record of one branch is never the record of another
site_holder() { printf '%s\n' "$DA_STATE/site-hold-$PROJ-$(site_lock_path | sha256sum | cut -c1-16).json"; }
# site_lock_path -> the lock file git takes for the site branch (refs/heads/SITE_BR.lock in the common git directory), as an absolute path
site_lock_path() { g rev-parse --path-format=absolute --git-path "refs/heads/$SITE_BR.lock" 2>/dev/null; }
# proc_start PID -> the start time of the process (field 22 of /proc/PID/stat, after the name, which may hold spaces); empty when it is not running or there is no /proc
proc_start() { awk '{ sub(/.*\) /, ""); print $20 }' "/proc/$1/stat" 2>/dev/null || true; }
# site_lock_check -> nothing when the site branch has no lock file (and it removes no record: a record is removed only by the release of the hold that wrote it). A lock file that the hold of a release site still running holds (its hold record names a live
# process with the start time it had) ends the verb (exit 1): wait for it. Any other lock file ends it too (exit 1), with the remedy: the holder the record names has
# ended (a hold whose git was killed could not remove the file; its record stays until the next hold of the branch replaces it, and the message says so), or, without
# such a record, qargi cannot tell who holds it. Either way another git writer may hold that
# path by now, so the remedy is to stop every git command that writes to the repository and only then to remove the file, if it is still there. The verb never
# removes a lock file itself; it runs before anything is built.
site_lock_check() {
  local lk rec pid st q
  lk=$(site_lock_path); rec=$(site_holder)
  [ -n "$lk" ] || return 0
  [ -e "$lk" ] || return 0
  q=$(jq -rn --arg l "$lk" '$l | @sh')
  if [ -f "$rec" ] && [ "$(jq -r '.lock // empty' "$rec" 2>/dev/null)" = "$lk" ]; then
    pid=$(jq -r '.pid // empty' "$rec" 2>/dev/null) st=$(jq -r '.start // empty' "$rec" 2>/dev/null)
    if [[ $pid =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null && [ "$(proc_start "$pid")" = "$st" ]; then
      fail "$SITE_BR is held by a release site that is still running (git update-ref, process $pid, holds $q): nothing was built or changed; run this again once it has ended"
    fi
    fail "$SITE_BR is locked by $q: the release site that held it (git update-ref, process ${pid:-unknown}) has ended without removing it. Nothing was built or changed, and the lock file is left as it is. Stop every git command that writes to $REPO; then, if the lock file is still there, remove it (rm -- $q) and run this again. The record of that hold, $rec, stays until the next hold of $SITE_BR replaces it"
  fi
  fail "$SITE_BR is locked by $q, and no release site holds it: a git command running in $REPO holds it, or one that was killed left it. Nothing was built or changed, and the lock file is left as it is. Stop every git command that writes to $REPO; then, if the lock file is still there, remove it (rm -- $q) and run this again"
}
# site_head_keep S0 WHAT RETRY -> site_head_hold S0, for a record of the site step made for the head S0 this run read and built (WHAT names that head in the messages,
# RETRY is the command that runs the step again): when the branch is elsewhere now, the step stays pending and the verb refuses (plan-stale, site-head); when the
# branch is at S0 and its lock is taken, it says so and exits 1. Nothing is recorded either way.
site_head_keep() {
  local cur
  site_head_hold "$1" && return 0
  cur=$(sha_of "$SITE_BR")
  if [ "$cur" = "$1" ]; then   # at S0, but its lock is taken: another git process is moving it now
    fail "$SITE_BR could not be held at ${1:0:7}, $2 (another git process holds its lock): the site step of the cut $(cut_get .token) of $VER stays pending, and nothing was recorded (run it again)"
  fi
  if [ -n "$cur" ]; then cur="at ${cur:0:7}"; else cur="gone (deleted)"; fi
  echo "qargi: $SITE_BR is $cur, not at ${1:0:7}, $2 (another run moved it after it was read): the site step of the cut $(cut_get .token) of $VER stays pending, and nothing was recorded ($3)" >&2
  refuse plan-stale moved=site-head
}
# site_head_release -> ends the transaction of site_head_hold (abort: it changed nothing) and waits for it; nothing when none is open
# A git that ended otherwise (killed) cannot have removed the branch's lock file: when it is there, the verb says so and names the command that removes it, and the hold
# record is kept for the next run (site_lock_check) until the next hold of the branch replaces it, which the message says too; else the record this hold wrote (SH_REC) is removed, when it still names this hold's process.
site_head_release() {
  local rc=0 lk q
  [ -n "$SH_PID" ] || return 0
  ( printf 'abort\n' 1>&"$SH_IN" ) 2>/dev/null   # a subshell: a git that was killed leaves a pipe with no reader, whose SIGPIPE then ends only the subshell
  { exec {SH_IN}>&- {SH_OUT}<&-; } 2>/dev/null
  wait "$SH_PID" 2>/dev/null || rc=$?
  lk=$(site_lock_path)
  if [ "$rc" != 0 ] && [ -n "$lk" ] && [ -e "$lk" ]; then
    q=$(jq -rn --arg l "$lk" '$l | @sh')
    echo "qargi: the hold of $SITE_BR ended abnormally and left its lock file $q (git update-ref, process $SH_PID, status $rc): no git command can move $SITE_BR until it is removed. Stop every git command that writes to $REPO; then, if the lock file is still there, remove it (rm -- $q)$([ -z "$SH_REC" ] || echo ". The record of this hold, $SH_REC, stays until the next hold of $SITE_BR replaces it")" >&2
  elif [ -n "$SH_REC" ] && [ "$(jq -r '.pid // empty' "$SH_REC" 2>/dev/null)" = "$SH_PID" ]; then
    rm -f "$SH_REC"
  fi
  SH_PID='' SH_IN='' SH_OUT='' SH_REC=''
}
# site_push_done DEST FP -> after the push of the site branch to DEST (the push addresses checked right before it, as SD_DEST spells them; FP their SD_FP) succeeded: records the site step
# done in the cut (cut_done). Under the cut the gate compared what the cut approved before
# anything was built; a `release site` of its own plan records it only when it pushed the site branch the cut's record names to the push addresses it names, exactly (cut_site_held):
# a push of another branch, to other addresses, or for a record that names none, leaves the cut's site step pending and says so.
site_push_done() {
  [ -n "$CUT" ] || cut_site_held push "$1" "$2" || return 0
  cut_done site "" "$tc"
}
# release_site_run -> `release site` whole: the checks, the plan (and its token), and with the approval the commit on the site branch, the push
# of the site branch to origin, and the journal line for that push, written once it has succeeded. It is the verb's body, and `finish` runs it too, in a subshell, as the last step of a cut that has a site step (release_finish_tail): the
# plan is printed and the step_gate is the cut's, so the one approval of the cut covers it. It dies (exit 1) when the build or the push fails; the commit then stays on the
# local site branch and the run again (qargi release site VERSION --plan TOKEN) pushes it. It ends the process only when there is nothing more to do.
release_site_run() {
  local tc s0 tree tok bout new srb0 jok mode=build pout sub bpush bdest bfp
  python3 -I "$RSITE" lead-only || exit $?
  site_answers || die "the site answers of $PROJ are not valid (qargi project validate $PROJ)"
  [ "$SITE_ON" = true ] || die "the site of $PROJ is not enabled: set site.enabled to true (qargi project set $PROJ site.enabled true; site.branch and site.config say where it lives)"
  tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || die "$(tag_none): the site is built from the tag"
  tag_owner_check site   # under release.tag_sign: the owner's signed tag, by its id
  [ -z "$TAG_OID" ] || tc=$(g rev-parse "$TAG_OID^{commit}")
  if [ -n "$CUT" ]; then cut_why site ''; [ -z "$CW_CODE" ] || step_gate site ''; fi   # a cut that does not cover the step is refused before anything is built
  s0=$(sha_of "$SITE_BR")
  if [ -z "$s0" ]; then
    g rev-parse -q --verify "refs/remotes/origin/$SITE_BR" >/dev/null && die "no local branch $SITE_BR: git -C $REPO branch $SITE_BR origin/$SITE_BR"
    die "no branch $SITE_BR (site.branch): the hand pages live there; make it once with git switch --orphan $SITE_BR"
  fi
  is_detached "$SITE_BR" || die "$SITE_BR is not in repo.detached: the site branch never meets the git-flow branches"
  g cat-file -e "$s0:$SITE_CONF" 2>/dev/null || die "$SITE_BR has no $SITE_CONF (site.config)"
  g cat-file -e "$s0:$SITE_PAGES" 2>/dev/null || die "$SITE_BR has no folder $SITE_PAGES beside $SITE_CONF: the hand pages live there"
  need_free "$SITE_BR"
  site_lock_check
  # the source is the tag's tree, extracted; the hand pages and site.json are the site branch's, in a temporary worktree of it
  SITESRC=$(mktemp -d "$DA_STATE/release-site-src.XXXXXX")
  g archive --format=tar "$tc" | tar -x -C "$SITESRC" || die "could not extract the tree of tag $VER"
  worktree "$s0"
  python3 -I "$RSITE" set-release "$WT/$SITE_CONF" "$VER" || exit 1
  git -C "$WT" rm -r -q --ignore-unmatch -- _site >/dev/null; rm -rf "${WT:?}/_site"
  bout=$(cd "$WT" && python3 -I "$(dirname "$0")/site.py" build --release "$VER" --source "$SITESRC" --pages "$WT/$SITE_PAGES" --config "$WT/$SITE_CONF" \
           --out "$WT/_site" --allow-root "$WT" </dev/null 2>&1) \
    || die "the site of $VER did not build; nothing was changed:"$'\n'"$(printf '%s\n' "$bout" | tail -n 25 | sed 's/^/  | /')"
  # the build runs to check the site (a page that does not build refuses), but its output is not committed: a Pages build of the branch needs _site/
  # empty. A _site/ that an earlier build committed is removed by the commit (the git rm above).
  rm -rf "${WT:?}/_site"
  git -C "$WT" add -A -- "$SITE_CONF"
  if git -C "$WT" diff --cached --ignore-submodules=none --quiet; then
    # the site branch is the build of VER already. When its tip is that build's commit and origin lacks it (a push that failed, or one never made), the run goes on to push it;
    # otherwise there is nothing to do
    sub=$(g log -1 --format=%s "$s0" --)
    site_remote_has "$s0"
    if [ "$SP" = no ] && [ "$sub" != "$SITE_SUBJECT $VER" ]; then
      echo "qargi: the site.json on $SITE_BR (at ${s0:0:7}) records release $VER already, but the tip is not the build commit ('$SITE_SUBJECT $VER'), and origin does not have it${RWHY:+ (origin was not asked: $RWHY)}: nothing was committed or pushed, and the site step is not done. Push $SITE_BR by hand (git -C $REPO push origin $SITE_BR), or put the build commit at its tip" >&2
      exit 1
    elif [ "$SP" = no ]; then mode=push
    elif [ -z "$CUT" ] && [ "$SP" = none ] && cut_site_recordable; then mode=record   # the build is there and the cut's step is pending: its plan records it
    else
      echo "the site on $SITE_BR (at ${s0:0:7}) is already the build of $VER: nothing to commit"
      if [ -n "$CUT" ]; then
        step_gate site ''
        # the step is recorded for the head read before the build (s0), as the record-only retry records it: held there until the record is written
        site_head_keep "$s0" "the head this run built" "qargi release site $VER --plan $PLAN_ARG runs the step again for the branch as it is now"
        site_record_done
        site_head_release
      fi
      exit 0
    fi
    tree=$(g rev-parse "$s0^{tree}")
  else
    tree=$(git -C "$WT" write-tree)
  fi
  site_dest
  # under release.tag_sign the tag object's id is one more line (tag-object): the plan is of the owner's signed tag, not only of its commit
  tok=$( { printf '%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n' "$PROJ" "$VER" "$tc" "$SITE_BR" "$s0" "$tree" "$SD_PUSH" "$SD_LINE"; [ -z "$TAG_OID" ] || printf '%s\n' "$TAG_OID"; } \
        | plan_token --basis "project:name version:name tag:sha site-branch:ref site-head:sha tree:sha site-push:label site-dest:name${TAG_OID:+ tag-object:sha}" --verb "release site" --target "$PROJ:$VER")
  echo "build the documentation site of $PROJ $VER: the tree of tag $VER (${tc:0:7}) with lib/site.py, and the hand pages of $SITE_BR (${s0:0:7}) in $SITE_PAGES"
  [ -z "$TAG_OID" ] || echo "  the tag $VER is the owner's signed tag object $TAG_OID (release.tag_sign), verified by its id just now ($(jq -r '.key_fingerprint // empty' <<<"$TAG_RCPT")); the token covers that id"
  site_later
  if [ -z "$SL_CUR" ]; then :
  elif [ "$SL_AT" = "$SITE_BR" ] || g merge-base --is-ancestor "refs/remotes/origin/$SITE_BR" "$s0" 2>/dev/null; then
    # the local branch has the later release (its own site.json, or origin's commit under its tip): the commit goes on top of it and a plain push is a fast-forward
    echo "a later release, $SL_CUR, is on the site branch ($SITE_CONF on $SL_AT records it): this replaces the site of $SL_CUR with the site of $VER$([ "$SD_PUSH" != true ] || echo ", and the push puts it on origin")"
  elif [ "$SD_PUSH" = true ]; then
    # only origin's branch, as the last fetch or push left it, has the later release: the local branch does not have that commit, so a plain push is not a fast-forward
    echo "a later release, $SL_CUR, is on origin's site branch as the last fetch or push left it ($SITE_CONF on $SL_AT records it), and the local $SITE_BR does not have that commit: the push of $SITE_BR is not a fast-forward of it, so origin refuses it while its branch is there (a plain push, no force) and keeps the site of $SL_CUR; the site of $VER stays on the local $SITE_BR"
  else
    echo "a later release, $SL_CUR, is on origin's site branch as the last fetch or push left it ($SITE_CONF on $SL_AT records it), and the local $SITE_BR does not have that commit: the site of $VER is built on the local $SITE_BR only (nothing is pushed)"
  fi
  if [ "$mode" = record ]; then
    echo "the site on $SITE_BR (at ${s0:0:7}) is already the build of $VER and the repository has no origin remote: the site is built to check it, and nothing is committed or pushed; the approval records the site step of the cut $(cut_get .token) of $VER done, which names $SITE_BR and no push addresses"
  elif [ "$mode" = push ]; then
    echo "the site on $SITE_BR (at ${s0:0:7}) is already the build of $VER, and origin does not have it: nothing is committed; $SITE_BR is pushed to origin (a plain push, no force; the push is journaled after it is made)"
  else
    echo "commit it on $SITE_BR: $SITE_CONF records release $VER; the build only checks the site, _site/ is not committed (and one an earlier build committed is removed)"
    if g remote get-url origin >/dev/null 2>&1; then echo "then push $SITE_BR to origin (a plain push, no force; the push is journaled after it is made); if the push fails the commit stays local: run release site again to plan and approve the remaining push (the token of this plan is stale once the commit exists)"
    else echo "the repository has no origin remote: nothing is pushed"; fi
  fi
  printf '%s\n' "$bout" | grep -E '^(warning|error|note):|^build:' | head -20 | sed 's/^/  | /'
  echo "  changes: $(git -C "$WT" diff --cached --ignore-submodules=none --shortstat | sed 's/^ *//')"
  [ "$SD_PUSH" != true ] || echo "  the approval covers the push of $SITE_BR to origin at $SD_SHOW (the push addresses, exactly); it is refused if the branch, origin or one of its push addresses is not this when it is applied"
  remote_report "$SITE_BR"
  if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi release site $VER --plan $tok --approved \"...\")"; exit 0; fi
  step_gate site "$tok"
  bpush=$SD_PUSH bdest=$SD_DEST bfp=$SD_FP   # what the gate held to: the token's (the record's under the cut, which cut_site_why compared)
  if [ "$mode" = record ]; then   # nothing moves: origin is still absent, and the step of the cut is recorded for the build that is on the branch
    site_dest_held "$bpush" "$bdest" "$bfp" "$s0"
    # the step is recorded for the head this run read, built and its token named (site-head): another run may have moved the branch since (an approved
    # release site of a later release), so it is held at s0 until the record is written, and a branch that is elsewhere leaves the step pending
    site_head_keep "$s0" "the head this run built and its plan named" "qargi release site $VER plans it again for the branch as it is now"
    audit_log "release:site" "$PROJ $VER $SITE_BR ${s0:0:12} (recorded)"
    echo "the site of $VER is on $SITE_BR at ${s0:0:7} already: it was built to check it, and nothing was committed or pushed"
    site_record_done
    site_head_release
    return 0
  fi
  if [ "$mode" = push ]; then new=$s0; audit_log "release:site" "$PROJ $VER $SITE_BR ${new:0:12} (pushed again)"
  else
    wcommit -m "$SITE_SUBJECT $VER" -m "Built by qargi release site from tag $VER (${tc:0:12}) with the hand pages of $SITE_BR at ${s0:0:12}: $SITE_CONF records release $VER; _site/ is not committed."
    new=$(git -C "$WT" rev-parse HEAD)
    g update-ref "refs/heads/$SITE_BR" "$new" "$s0" || die "$SITE_BR moved meanwhile; nothing was changed (run it again)"
    journal_ref "$REPO" "refs/heads/$SITE_BR" "$s0" "$new" "release:site"
    audit_log "release:site" "$PROJ $VER $SITE_BR ${new:0:12}"
  fi
  # The push of the site branch moves a ref of origin that a run prepared earlier knew, and its line in the ref journal is made after the push has succeeded, as the lines of the
  # other pushes of this file are: from what origin had to the commit pushed, both as the push itself reported them (push_outcome), with the verb, when the line can
  # name the repository the push went to (push_journal_url). A run prepared before the push, or while it was made, has the line from its own start on and verifies once it is made. A push that fails leaves no line, so nothing in the journal explains a move
  # that was not made (a plain push that origin rejected cannot explain a later forced update), and one made by hand is recorded with qargi ref note.
  site_dest_held "$bpush" "$bdest" "$bfp" "$new"
  remote_tip "$SITE_BR"
  case $RSTATE in
    found) srb0=$RTIP;;
    absent) srb0='';;
    none) srb0=-;;
    *) srb0=$(remote_was "$SITE_BR");;
  esac
  if [ "$srb0" = - ]; then
    echo "built the site of $VER on $SITE_BR at ${new:0:7}; nothing was pushed"
    echo "the repository has no origin remote: push $SITE_BR where the site is deployed from"
    # the step of a recorded cut is recorded for the commit this run made, held there until the record is written, as the record-only retry holds the head it
    # built: another run may move the branch once its update-ref is done, and a branch that is elsewhere leaves the step pending (plan-stale, site-head)
    if [ -f "$CUTREC" ]; then
      if [ -n "$CUT" ]; then site_head_keep "$new" "the commit this run made" "qargi release site $VER --plan $PLAN_ARG runs the step again for the branch as it is now"
      else site_head_keep "$new" "the commit this run made" "qargi release site $VER plans it again for the branch as it is now"; fi
    fi
    site_record_done
    site_head_release
    return 0
  fi
  [ "$mode" = push ] || echo "built the site of $VER on $SITE_BR at ${new:0:7}"
  # the secret scan of exactly what the push of the site branch sends (gitflow.sh, push_secret_scan): from the tip origin has for it, asked live, else the whole
  # history of the site commit (the site branch shares no history with the code); a scan that does not pass refuses (push-secret-scan) and nothing is pushed
  push_secret_scan "release site" "nothing was pushed: the site commit ${new:0:7} is on the local $SITE_BR" "$SITE_BR" "$new"
  site_dest_held "$bpush" "$bdest" "$bfp" "$new"   # right before the push, which names origin: the question to origin above took time
  push_journal_url ${SD_RAW[@]+"${SD_RAW[@]}"}   # the repository a journal line of the push names, read with the push addresses right before it
  if pout=$(GIT_TERMINAL_PROMPT=0 g push --porcelain --no-progress --no-follow-tags origin "$new:refs/heads/$SITE_BR" 2>&1 </dev/null); then
    echo "pushed $SITE_BR (${new:0:7}) to origin"
    # a journal line is written only for a move the push reported (push_outcome), from the values it reported, and only when it can name the repository the push went
    # to: origin's one push address is its fetch address, which the line names (push_journal_url); otherwise the verb says why there is none
    jok=0
    push_outcome "$pout" "refs/heads/$SITE_BR" "$srb0" "$new"
    if [ "$PS_STATE" = unchanged ]; then
      echo "origin had $SITE_BR at ${new:0:7} already: nothing moved there, and nothing is journaled"
    elif [ "$PS_STATE" != updated ]; then
      echo "the push of $SITE_BR to origin is not journaled ($PS_WHY): a run prepared before the push will not verify and must be prepared again"
    elif [ -z "$PJ_URL" ]; then
      echo "the push of $SITE_BR to origin is not journaled ($PJ_WHY): a run prepared before the push will not verify and must be prepared again"
    else
      journal_line "$REPO" "refs/heads/$SITE_BR" "$PS_OLD" "$PS_NEW" "release:site" "$PJ_URL" '' strict && jok=1   # the result of the append itself: a journal that could not be written is not claimed
      if [ "$jok" = 1 ]; then
        echo "journaled the push of $SITE_BR to origin (${PS_OLD:+${PS_OLD:0:7} to }${PS_NEW:0:7}, as the push reported it; origin's one push address is its fetch address, which the line names), so a run prepared before it still verifies"
      else
        echo "the push of $SITE_BR to origin could not be journaled (see above): a run prepared before the push will not verify and must be prepared again"
      fi
    fi
    site_push_done "$bdest" "$bfp"   # the destination site_dest_held held the push to, right before it: origin is not read again
    return 0
  fi
  echo "qargi: the push of $SITE_BR to origin failed:" >&2
  printf '%s\n' "$pout" | tail -n 8 | sed 's/^/  | /' >&2
  case $pout in *"non-fast-forward"*|*"fetch first"*) echo "origin has commits on $SITE_BR that this one lacks: git -C $REPO fetch origin $SITE_BR, rebase $SITE_BR onto origin/$SITE_BR, then run this again" >&2;; esac
  if [ -n "$CUT" ]; then echo "the site commit ${new:0:7} is on the local $SITE_BR: run qargi release site $VER --plan $PLAN_ARG again (it pushes that commit and journals the push)" >&2
  else echo "the site commit ${new:0:7} is on the local $SITE_BR: run qargi release site $VER again (it pushes that commit and journals the push; it plans the remaining push anew and takes its own approval, the token of the plan just applied is stale, the site branch has the commit now)" >&2; fi
  echo "or push it by hand with: git -C $REPO push origin $SITE_BR (a push made by hand is not journaled, and a run prepared before it will not verify)" >&2
  exit 1
}
# site_with_finish -> 0 when `finish` does the site step too: under the approved cut (CUT), when the cut has a site step that is not done, its record says that the approval covered
# the push of the site branch (site_push true, written at the approval only for a cut planned with an origin, so with a push step, and a site step; a record without the field, or whose
# steps have no push, says no), the project's site is enabled and no later release is on the site branch (site_later: the cut does not cover a site that would replace it, and
# cut_why refuses the step). It returns 1 with SL_CUR set in that last case only, so finish can say why the step is not run.
site_with_finish() {
  SL_CUR=''
  [ -n "$CUT" ] || return 1
  jq -e '(.steps | index("site") != null) and (.steps | index("push") != null) and (.done.site == null) and (.site_push == true)' "$CUTREC" >/dev/null 2>&1 || return 1
  site_answers 2>/dev/null && [ "$SITE_ON" = true ] || return 1
  site_later
  [ -z "$SL_CUR" ]
}
# after_release: the methodology's steps after a release (methodology.json after_release) whose answer is true, as "next: ..." lines
after_release() { python3 -I "$RSITE" next "$af" "$METH" "$VER" 2>/dev/null || true; }

# release_finish_tail -> everything `finish` does once the merges are made, the tag exists and (with an origin) the push is done: the journal
# lines, the local branches, the deletion of the release branch, the audit line, the notices. It reads m0 s0 nm ns rm0 rs0 rb0 k1 k2 second h
# tagsha PUSHED KEEP IGNORED IGNORE_CHECKS CHECKS_FOR LOCAL_PASS (set by the finish, or loaded from the intent record by release_finish_resume) and marks each step in the
# record (gitflow.sh, intent_*), so a run that was cut off does only what is left. The record goes last.
release_finish_tail() {
  local key=$KIND-$VER
  if ! intent_marked "$key" journal; then
    [ -z "$PUSHED" ] || receipts_journal "$key" "$KIND:finish"   # only the moves the receipts of the push hold: on a resume too
    journal_ref "$REPO" "refs/tags/$VER" "" "$tagsha" "$KIND:finish"
    intent_mark "$key" journal
  fi
  if ! intent_marked "$key" refs; then
    move_ref refs/heads/master "$nm" "$m0" && move_ref "refs/heads/$second" "$ns" "$s0" || die "origin has the release but master or $second moved locally meanwhile: git fetch origin, then check master and $second against origin"
    journal_ref "$REPO" refs/heads/master "$m0" "$nm" "$KIND:finish"
    journal_ref "$REPO" "refs/heads/$second" "$s0" "$ns" "$KIND:finish"
    merge_forget "$k1" "$k2"; rm -f "$DA_STATE/conflicts/$PROJ-$k2.master"
    intent_mark "$key" refs
  fi
  if [ -z "$KEEP" ] && ! intent_marked "$key" branch; then
    # the lead's own commits on the branch (a fix, the entries of a hotfix) moved it with git, so the journal is first brought up to the released head
    # (journal_reach): a run prepared before such a commit then finds the deletion too
    if [ "$(sha_of "$BR")" = "$h" ]; then
      brwt=$(wt_of "$BR")
      if wt_drop "$BR"; then g update-ref -d "refs/heads/$BR" "$h"; journal_reach local "refs/heads/$BR" "$h" "$KIND:finish"; journal_ref "$REPO" "refs/heads/$BR" "$h" "" "$KIND:finish"
      else echo "qargi: warning: kept $BR and its worktree $brwt: $WT_WHY. The $KIND is done and needs neither: remove the worktree, then delete the branch (git branch -D $BR)" >&2; fi
    elif branch_exists "$BR"; then echo "note: $BR is at $(sha_of "$BR") now, not at the released ${h:0:7}: it is not deleted" >&2; fi
    intent_mark "$key" branch
  fi
  if ! intent_marked "$key" audit; then audit_log "release:finish" "$PROJ $VER$(checks_audit)"; intent_mark "$key" audit; fi
  [ -z "$IGNORED" ] || echo "checks ignored on your word: $IGNORE_CHECKS"
  echo "merged $BR into master (tagged $VER), then tag $VER (the master merge commit ${nm:0:7}) into $second (${ns:0:7})${KEEP:+; kept $BR}$([ -n "$KEEP" ] || branch_exists "$BR" || echo "; deleted $BR")"
  [ "$second" != develop ] || parking_follow
  if [ -n "$PUSHED" ]; then
    if [ -z "$KEEP" ] && [ -n "$rb0" ]; then
      if [ "$PDEST" = - ]; then echo "note: the record of this finish does not name the push addresses of origin its plan covered: origin/$BR is not deleted (delete it by hand once you have checked origin)" >&2
      elif ! push_dest_held "$PDEST" "$PFP" "the deletion of $BR"; then echo "note: origin/$BR is not deleted: a push to origin does not go where the plan of the finish showed" >&2
      else
        push_journal_url ${SD_RAW[@]+"${SD_RAW[@]}"}   # the repository the line names, read with the push addresses right before the deletion
        # leased to the tip the finish fetched (rb0), as feature finish leases its deletion: a commit pushed there since is not deleted, and the journal line starts at rb0
        if g push -q --no-follow-tags --force-with-lease="refs/heads/$BR:$rb0" origin ":refs/heads/$BR" 2>/dev/null; then
          journal_reach remote "refs/heads/$BR" "$rb0" "$KIND:finish"
          if [ -n "$PJ_URL" ]; then journal_line "$REPO" "refs/heads/$BR" "$rb0" "" "$KIND:finish" "$PJ_URL" ''; else echo "qargi: warning: the deletion of origin/$BR is not journaled ($PJ_WHY)" >&2; fi
        else echo "note: could not delete origin/$BR (it moved since the fetch of the finish, or origin refused)" >&2; fi
      fi
    fi
    echo "pushed master, $second and tag $VER"
  else
    echo "no origin remote: nothing was pushed"
  fi
  lead_advice
  if ! intent_marked "$key" after; then after_steps_record; intent_mark "$key" after; fi
  site_now='' site_own=''; if site_with_finish; then site_now=1; elif [ -n "$SL_CUR" ]; then site_own=$SL_CUR site_own_at=$SL_AT; fi
  if [ -n "$site_now" ]; then after_release | grep -vxF "next: qargi release site $VER" || true; else after_release; fi   # the site step is done below, not left as a next step
  cut_done finish "$h" "$nm"   # the commit the tag is on: site is held to it
  intent_clear "$key"   # the release is complete: a site step that fails below does not reopen it
  [ -z "$site_own" ] || echo "the site step of the cut $PLAN_ARG is not run: a later release, $site_own, is on the site branch ($SITE_CONF on $site_own_at records it), and the site of $VER would replace it, which the cut does not cover: the site of $VER takes its own plan and approval (qargi release site $VER), whose plan says so"
  if [ -n "$site_now" ]; then
    # the site step of the cut, under the same approval, after the push that is final: in a subshell (its EXIT trap removes its worktree and the extracted tag), so that a failure of the
    # build or of the push of the site branch ends the step and not this command before it says that the release stands
    site_rc=0; ( trap 'cleanup; [ -z "$SITESRC" ] || rm -rf "$SITESRC"' EXIT; release_site_run ) || site_rc=$?
    if [ "$site_rc" != 0 ]; then
      echo "qargi: the release $VER is done${PUSHED:+ and pushed} and stands; only its site step failed (see above). Retry it with the same approval: qargi release site $VER --plan $PLAN_ARG" >&2
      exit 1
    fi
  fi
  cut_next
}
# finish_resume_dests KEY -> before a finish that was cut off after its push is completed: origin's push addresses are the ones its plan covered (ctx.dest of the
# record, compared through ctx.dest_fp: a record with ctx.dest and no ctx.dest_fp names none that binds, and is refused), and each holds what the finish pushed
# (finish_dests_have). A record without ctx.dest (written before the push addresses were bound to the approval of a finish) names no addresses: RD_FRESH is then
# set, and the plan of the completion shows the push addresses origin has now, each asked here, and its token covers them (release_finish_resume); origin's
# release branch is not deleted (the record names no addresses its approval covered). A cut, whose approval did not see those addresses, does not cover that
# completion: it takes a plan of its own. Otherwise it fails with nothing changed: the release is not complete at every address its
# approval covered, and the next step is the lead's (push what is missing there, then run finish again).
RD_FRESH=''
finish_resume_dests() {
  local f bound bfp
  f=$(intent_file "$1"); RD_FRESH=''
  bound=$(jq -r 'if (.ctx.dest | type) == "string" then .ctx.dest else "-" end' "$f"); bfp=$(jq -r 'if (.ctx.dest_fp | type) == "string" then .ctx.dest_fp else "-" end' "$f")
  site_dest_read || fail "$SD_ERR"
  if [ "$bound" = - ]; then
    [ -z "$CUT" ] || fail "the record of the interrupted finish of $VER does not name the push addresses its plan covered, so the cut does not cover its completion for the push addresses origin has now (${SD_SHOW:-none}): nothing was changed. Complete it with a plan of its own, which shows them: qargi release finish $VER${HOTFIX:+ --hotfix}"
    RD_FRESH=1
  else [ "$bfp" = "$SD_FP" ] || fail "the interrupted finish of $VER pushed to origin at $(dest_show "$bound") (its record), and a push to origin goes to ${SD_SHOW:-nothing}$(dest_alike "$bound" "$SD_DEST") now: whether every address it pushed to took its push cannot be asked. Nothing was changed; set origin's push addresses back, or look at each address and then $(intent_remove_advice "$1")"
  fi
  finish_dests_have "$1" ${SD_RAW[@]+"${SD_RAW[@]}"} \
    || fail "the interrupted finish of $VER is not complete at every push address of origin: $FD_WHY. Nothing was changed: push what is missing there (or look at each address), then run qargi release finish $VER${HOTFIX:+ --hotfix} again"
}
# release_finish_resume -> a finish of VER that was cut off after its push (intent_probe said so): shows what is left, and with --plan and --approved
# does it (release_finish_tail). The values are the record's, not the command line's; the plan token covers the record, and for a record that names no push
# addresses (RD_FRESH) the push addresses origin has now too (SD_LINE).
release_finish_resume() {
  local key=$KIND-$VER f tok
  f=$(intent_file "$key")
  m0=$(jq -r '.refs[0].local_old' "$f"); rm0=$(jq -r '.refs[0].origin_old' "$f"); nm=$(jq -r '.refs[0].new' "$f")
  s0=$(jq -r '.refs[1].local_old' "$f"); rs0=$(jq -r '.refs[1].origin_old' "$f"); ns=$(jq -r '.refs[1].new' "$f"); tagsha=$(jq -r '.refs[2].new' "$f")
  h=$(jq -r '.ctx.head' "$f"); second=$(jq -r '.ctx.second' "$f"); KEEP=$(jq -r '.ctx.keep' "$f"); IGNORED=$(jq -r '.ctx.ignored' "$f"); IGNORE_CHECKS=$(jq -r '.ctx.ignore_checks' "$f"); CHECKS_FOR=$(jq -r '.ctx.checks_for // ""' "$f"); LOCAL_PASS=$(jq -r '.ctx.local_pass // ""' "$f")
  rb0=$(jq -r '.ctx.rb0' "$f"); k1=$(jq -r '.ctx.k1' "$f"); k2=$(jq -r '.ctx.k2' "$f"); PUSHED=''; [ "$(jq -r '.pushed' "$f")" != true ] || PUSHED=1
  # the push addresses the plan of the finish covered and their fingerprint, for the deletion still to come (a record without the fingerprint names none that binds)
  PDEST=$(jq -r 'if (.ctx.dest | type) == "string" and (.ctx.dest_fp | type) == "string" then .ctx.dest else "-" end' "$f"); PFP=$(jq -r '.ctx.dest_fp // ""' "$f")
  PR_SCOPE=$(jq -r '.ctx.pr_scope // empty' "$f")
  tok=$( { jq -S -c 'del(.done)' "$f"; [ -z "$RD_FRESH" ] || printf '%s\n' "$SD_LINE"; } | plan_token --basis "record:name${RD_FRESH:+ push-dest:name}" --verb "release finish" --target "$PROJ:$VER")
  echo "finish $KIND $VER of $PROJ was cut off$([ -n "$PUSHED" ] && echo ": origin holds the release (master, $second and the tag, asked just now)" || echo " (no origin)"); finishing it:"
  echo "  merge into: master (tag $VER), then the tag into $second; $([ -n "$PUSHED" ] && echo "push: yes, to origin/master, origin/$second and the tag $VER (origin holds them already)" || echo "push: no, master and $second stay local (no origin)")"
  echo "  master ${m0:0:7} -> ${nm:0:7}; $second ${s0:0:7} -> ${ns:0:7}; tag $VER ${tagsha:0:7}${KEEP:+; $BR is kept}$([ -n "$KEEP" ] || echo "; $BR is deleted")"
  echo "  steps already done: $(jq -r '.done | if length == 0 then "none" else join(", ") end' "$f")"
  [ -z "$RD_FRESH" ] || echo "  push addresses: $SD_SHOW (the record of the interrupted finish does not name the push addresses its plan covered: these are origin's now, each asked just now and holding what the finish pushed; the approval covers them$([ -n "$KEEP" ] || [ -z "$rb0" ] || echo ", and origin/$BR is not deleted"))"
  [ -z "$FD_NOTE" ] || echo "  asked by their address, without the settings of remote origin (remote.origin.*: a proxy, an upload-pack program), which do not apply to them: $FD_NOTE"
  ! site_with_finish || echo "  then the site step of the cut $PLAN_ARG: build the site of $VER on $SITE_BR and push $SITE_BR to origin$([ -n "$PUSHED" ] || echo " (no origin: nothing is pushed)")"
  # as in the plan of the finish: the commits made with git that the deletions still to come take into the journal
  if [ -z "$KEEP" ]; then
    intent_marked "$key" branch || [ "$(sha_of "$BR")" != "$h" ] || journal_reach_plan local "refs/heads/$BR" "$h"
    [ -z "$PUSHED" ] || [ -z "$rb0" ] || journal_reach_plan remote "refs/heads/$BR" "$rb0"
  fi
  if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi release finish $VER${HOTFIX:+ --hotfix} --plan $tok --approved \"...\")"; exit 0; fi
  [ -n "$CUT" ] || need_plan "$tok"   # under the cut the finish was approved with it; the record of the cut-off run says what is left
  [ -n "$tagsha" ] || die "the record of the interrupted finish has no tag: $(intent_remove_advice "$key"), then start again"
  if [ -z "$(g rev-parse -q --verify "refs/tags/$VER" 2>/dev/null || true)" ]; then
    [ -n "$PUSHED" ] && g fetch -q origin "refs/tags/$VER:refs/tags/$VER" 2>/dev/null || die "the tag $VER is missing here and could not be fetched from origin"
  fi
  [ "$(g rev-parse "refs/tags/$VER")" = "$tagsha" ] || die "the tag $VER is not the one the interrupted finish made ($tagsha): nothing was changed"
  g cat-file -e "$nm^{commit}" 2>/dev/null && g cat-file -e "$ns^{commit}" 2>/dev/null || die "the merge commits of the interrupted finish are not in $REPO: nothing was changed"
  need_free master "$second"; [ -n "$KEEP" ] || [ -n "$(wt_of "$BR")" ] || need_free "$BR"   # the tail keeps a worktree with changes, and its branch
  release_finish_tail
}
# fc_clean -> removes the temporary directory of finish_changelog (d, when it was made) and FC_DROP, the bookkeeping file (the .master file) this run wrote for the merge it
# gives up; fc_fail MESSAGE -> the same, then fail MESSAGE. finish_changelog ends through them on every refusal
fc_clean() { [ -z "${d:-}" ] || rm -rf -- "$d"; [ -z "${FC_DROP:-}" ] || rm -f -- "$FC_DROP"; }
fc_fail() { fc_clean; fail "$1"; }
# finish_changelog TARGET MERGE TRUTH MODE -> FC_COMMIT: the merge commit MERGE into TARGET (master, or the second target) as finish uses it, held to the released section of
# VER in the CHANGELOG.md of TRUTH (the head that is released, for master; the tagged master merge commit, for the second target): the tag's section is the truth. A merge
# with the union driver (.gitattributes) keeps the entries both sides added at one place, and release start put the dated heading above the categories that the other side
# still has under the unreleased heading, so an entry made there during the release lands in the released section. MODE move (develop): when the merge only adds entries
# to the section, FC_COMMIT is a commit like MERGE (its parents, message and author) whose CHANGELOG.md has the section as TRUTH has it and those entries back under the
# unreleased heading (release_layout.py merged-section), and a note names them. Anything else, and MODE refuse (master, and the open release branch a hotfix goes
# into), stops the finish before anything is tagged,
# pushed or moved; the merge commits stay unreferenced objects. Nothing is checked when TRUTH has no CHANGELOG.md; a TRUTH whose CHANGELOG.md has no released section
# of VER refuses (finish refuses such a release branch before its plan, and the hotfix check below its own). A MERGE without one (a delete/modify conflict resolved
# by keeping the deletion) is read as an empty changelog, so it is refused when TRUTH has the released section. A merge resolved by hand (--resolved) is held to
# the same rule, and the refusal says where that resolution is kept (merge_step's .done file), to be removed for a resolution anew. Every refusal, the early ones (no
# temporary directory, a CHANGELOG.md that cannot be read) too, removes the temporary directory and FC_DROP, the bookkeeping file this run wrote for the merge it gives up (fc_fail).
finish_changelog() {
  local target=$1 m=$2 truth=$3 mode=$4 d='' rc=0 out fm blob tree an ae ad lines how nofile=''
  local -a ps=()
  FC_COMMIT=$m
  g cat-file -e "$truth:CHANGELOG.md" 2>/dev/null || return 0
  g cat-file -e "$m:CHANGELOG.md" 2>/dev/null || nofile=1
  d=$(mktemp -d) || fc_fail "could not make a temporary directory: nothing was tagged, pushed or moved"
  if [ -n "$nofile" ]; then : > "$d/merged"; else g cat-file blob "$m:CHANGELOG.md" > "$d/merged"; fi \
    && g cat-file blob "$truth:CHANGELOG.md" > "$d/tag" || fc_fail "could not read the CHANGELOG.md of the merge into $target: nothing was tagged, pushed or moved"
  out=$(python3 -I "$RL" merged-section "$d/tag" "$d/merged" "$VER" "$af" "$d/new" "$mode") || rc=$?
  [ -z "$nofile" ] || out=$'why\tthe merge has no CHANGELOG.md'$'\n'"$out"   # the reason of the refusal, before the one of the empty file
  [ "$rc" != 0 ] || { rm -rf "$d"; return 0; }   # the section is the tag's
  if [ "$rc" = 3 ]; then
    fm=$(g ls-tree "$m" -- CHANGELOG.md | awk '{print $1}')
    mapfile -t ps < <(g rev-list --parents -n 1 "$m" | tr ' ' '\n' | tail -n +2)
    an=$(g log -1 --format=%an "$m") ae=$(g log -1 --format=%ae "$m") ad=$(g log -1 --format=%ad --date=raw "$m")
    g cat-file commit "$m" | sed '1,/^$/d' > "$d/msg"
    if blob=$(g hash-object -w --no-filters -- "$d/new") && GIT_INDEX_FILE=$d/index g read-tree "$m" && GIT_INDEX_FILE=$d/index g update-index --cacheinfo "$fm,$blob,CHANGELOG.md" \
       && tree=$(GIT_INDEX_FILE=$d/index g write-tree) && [ "${#ps[@]}" = 2 ] \
       && FC_COMMIT=$(GIT_AUTHOR_NAME=$an GIT_AUTHOR_EMAIL=$ae GIT_AUTHOR_DATE=$ad g commit-tree "$tree" -p "${ps[0]}" -p "${ps[1]}" -F "$d/msg"); then
      rm -rf "$d"
      echo "note: the merge into $target put entries of $target under the heading of $VER in CHANGELOG.md, which the tag does not have there: they are moved back under the unreleased heading, each in its category (the section of $VER is the tag's):"
      printf '%s\n' "$out" | awk -F '\t' '$1 == "moved" { print "  " ($2 == "" ? "" : $2 ": ") $3 }'
      return 0
    fi
    fc_fail "could not make the merge into $target with the entries moved: nothing was tagged, pushed or moved"
  fi
  fc_clean
  [ "$rc" != 4 ] || fail "the CHANGELOG.md of ${truth:0:7}, the truth of the merge into $target, has no released section of $VER, so the merge cannot be held to it: nothing was tagged, pushed or moved"
  [ "$rc" = 1 ] || fail "the CHANGELOG.md of the merge into $target could not be compared with the released section of $VER (exit $rc): nothing was tagged, pushed or moved"
  lines=$(printf '%s\n' "$out" | awk -F '\t' '$1 == "added" { print "  added:   " $2 } $1 == "missing" { print "  missing: " $2 }' | head -n 20)
  how=$(printf '%s\n' "$out" | awk -F '\t' '$1 == "why" { print $2; exit }')
  local again='' key=${k2:-}
  [ "$target" != master ] || key=${k1:-}   # the merge into master and the one into the second target each keep their own resolution
  [ -z "${RESOLVED:-}" ] || [ ! -f "$DA_STATE/conflicts/$PROJ-$key.done" ] \
    || again=". The merge you resolved by hand is kept ($DA_STATE/conflicts/$PROJ-$key.done) and is used again: remove that file to merge anew"
  if [ "$target" != master ] && [ "$target" != develop ]; then   # the open release branch a hotfix goes into: the section of the hotfix sits beside the release's own
    fail "the merge of tag $VER into $target gives the section of $VER in CHANGELOG.md other lines than the tag has (${how:-it differs}): nothing was merged, tagged or pushed."$'\n'"$lines"$'\n'"Keep the section of $VER as the tag will have it, byte for byte ($BR at ${h:0:7}: git -C $REPO show ${h:0:12}:CHANGELOG.md), beside the sections of $target: a merge resolved by hand keeps it with the release branch's own file, and a merge without a conflict that changed it needs that section committed on $target, then the finish planned again$again"
  fi
  if [ "$target" = master ]; then
    fail "the merge of $BR into master gives the section of $VER in CHANGELOG.md other lines than $BR has (${how:-it differs}), so the tag would not carry the notes that were released: nothing was merged, tagged or pushed."$'\n'"$lines"$'\n'"Bring what master has into $BR, each entry under the heading where it belongs (qargi release fix $VER${HOTFIX:+ --hotfix} makes the worktree; merge master there), push it and wait for the checks, then plan the finish again$again"
  fi
  fail "the merge of tag $VER into $target gives the section of $VER in CHANGELOG.md other lines than the tag has (${how:-it differs}): nothing was merged, tagged or pushed."$'\n'"$lines"$'\n'"On $target, make the section of $VER of CHANGELOG.md what the tag will have ($BR at ${h:0:7}: git -C $REPO show ${h:0:12}:CHANGELOG.md) and put the entries of $target that are not released under the unreleased heading, commit that on $target, then plan the finish again$again"
}

# rel_valid: the release answers of the project must be valid before a verb relies on them
rel_valid() { python3 -I "$RS" config "$af" || die "the release answers of $PROJ are not valid (qargi project validate $PROJ)"; }
# man_pages_at REF: the manual pages a release dates, one per line: release.man_pages, else the man/*.1 files tracked at REF
man_pages_at() {
  if jq -e '(.release? // {}) | has("man_pages")' "$af" >/dev/null 2>&1; then jq -r '.release.man_pages[]' "$af"
  else g ls-tree -r --name-only "$1" | grep -E '(^|/)man[0-9]?/[^/]+\.[1-9]$' || true; fi
}
# fragments_dir -> the answer release.changelog.fragments (empty: no answer, and the changelog is the only place for notes)
fragments_dir() { jq -r '(.release? // {}).changelog.fragments // empty' "$af"; }
# fragments_at REF -> the changelog fragments in the directory of the answer at REF, one to a line: any file in it but README* and .gitkeep (release_layout.py fragments)
fragments_at() {
  local d; d=$(fragments_dir); [ -n "$d" ] || return 0
  g ls-tree -r -z --name-only "$1" -- "$d" | python3 -I "$RL" fragments || true
}
# fragments_check REF -> with the answer release.changelog.fragments: refuses (release-fragments-unfolded) while the directory at REF, the head of the branch, holds a fragment, or while the
# released section of the changelog there is empty or missing, or the changelog itself is: a branch that deletes its fragments together with the section or the file did not fold
# them. The fix is to fold them in the fix worktree, commit, and record the commits. A check that does not depend on the ones around it (DRY_INDEP).
fragments_check() {
  local d n rc=0 why=''
  d=$(fragments_dir); [ -n "$d" ] || return 0
  n=$(fragments_at "$1" | grep -c . || true)
  if [ "$n" -gt 0 ]; then
    why="$d holds $n fragment$([ "$n" = 1 ] || echo s) at the head of $BR (${1:0:7}); fold $([ "$n" = 1 ] && echo it || echo them) into the changelog's section of $VER in the fix worktree (qargi release fix $VER${HOTFIX:+ --hotfix} makes it), remove $([ "$n" = 1 ] && echo it || echo them), commit, then qargi release fix $VER${HOTFIX:+ --hotfix} --record"
  elif ! g cat-file -e "$1:CHANGELOG.md" 2>/dev/null; then
    why="$BR (${1:0:7}) has no CHANGELOG.md, so the notes of $VER that $d stood for are nowhere: restore it with the section of $VER in the fix worktree (qargi release fix $VER${HOTFIX:+ --hotfix} makes it), commit, then qargi release fix $VER${HOTFIX:+ --hotfix} --record"
  else
    # a pipe, not a file: nothing is left in the state directory, in a dry run least of all
    g show "$1:CHANGELOG.md" 2>/dev/null | python3 -I "$RL" section-empty - "$VER" "$af" || rc=$?
    case $rc in
      1) why="the section of $VER in the CHANGELOG.md of $BR (${1:0:7}) has no notes: fold the fragments of $d into it in the fix worktree, commit, then qargi release fix $VER${HOTFIX:+ --hotfix} --record";;
      2) why="the CHANGELOG.md of $BR (${1:0:7}) has no released section for $VER, so the fragments of $d were removed with it or never folded: restore the section with the notes in the fix worktree, commit, then qargi release fix $VER${HOTFIX:+ --hotfix} --record";;
    esac
  fi
  [ -n "$why" ] || return 0
  REFUSE_MORE=$why
  DRY_INDEP=1
  refuse release-fragments-unfolded verb="release $verb" count="$n"
  DRY_INDEP=''
  return 0
}
# has_answer KEY -> whether the release answer KEY (release.KEY) is set
has_answer() { jq -e --arg k "$1" '(.release? // {}) | has($k)' "$af" >/dev/null 2>&1; }
# answer_text KEY -> the release answer KEY as one line for a plan: the words of a list, the text of a command line ({version} is replaced when it runs)
answer_text() { jq -r --arg k "$1" '.release[$k] | if type == "array" then join(" ") else . end' "$af"; }
# run_answer KEY DIR NOTHING -> release.KEY (a list of words, run without a shell, or a command line, run by bash -c; {version} replaced in either, and
# QARGI_RELEASE_VERSION set) runs in DIR with no input; a non-zero exit ends the verb with the tail of its output and NOTHING (what was not done)
run_answer() {
  local cmd=() out rc=0
  if [ "$(jq -r --arg k "$1" '.release[$k] | type' "$af")" = array ]; then
    mapfile -d '' -t cmd < <(jq -j --arg k "$1" --arg v "$VER" '.release[$k][] | split("{version}") | join($v), "\u0000"' "$af")
  else cmd=(bash -c "$(jq -r --arg k "$1" --arg v "$VER" '.release[$k] | split("{version}") | join($v)' "$af")"); fi
  [ "${#cmd[@]}" -gt 0 ] || return 0
  out=$(run_clean "$2" env QARGI_RELEASE_VERSION="$VER" "${cmd[@]}" </dev/null 2>&1) || rc=$?
  [ "$rc" = 0 ] || die "release.$1 failed (exit $rc): ${cmd[*]}"$'\n'"$(printf '%s\n' "$out" | tail -n 15 | sed 's/^/  | /')"$'\n'"$3"
}
# preflight_key -> the answer that is the preflight of this verb: for a hotfix release.hotfix_preflight when it is set (the stored preflight may need content
# only the fix has, or not suit a hotfix), else release.preflight; nothing when neither is set
preflight_key() {
  if [ "$KIND" = hotfix ] && has_answer hotfix_preflight; then echo hotfix_preflight
  elif has_answer preflight; then echo preflight; fi
}
# run_preflight DIR: the preflight (preflight_key; an argv list, or a command line run by bash -c; {version} replaced) runs in DIR with no input; a non-zero
# exit ends the verb with the tail of its output. It runs before the verb changes anything.
run_preflight() { local k; k=$(preflight_key); [ -z "$k" ] || run_answer "$k" "$1" "nothing was changed"; }

# --- release pull requests. The git-flow merge target is master, including for hotfixes.
PR_TOOL=$QARGI_TOOL/lib/release_pr.py
PR_DOC=docs/flow/git-flow.md   # its section on release checks shows the two workflow lines
PR_BASE=master
PR_SCOPE=local PR_TARGET='' TS_PR_STATUS=''
# For checks_decide: the state of the checks that the words of --ignore-checks were given for, the one the plan in force showed, the head whose pass of the whole suite it
# required when it passed the checks over, and the merge into master once it is made
CHECKS_FOR='' CHECKS_SEEN='' LOCAL_PASS='' nm=''
# Only the phase and check state belong in the contract. Keep the specific
# evidence and the outcome of the push in the human diagnostic.
pr_identity_refuse() {
  REFUSE_MORE=$2
  refuse release-pr-identity verb="release $verb" phase="$1"
}
# A failed lookup can invalidate a previously confirmed scope. Stop even
# on override, but don't claim we observed a different pull request.
pr_scope_refuse() {
  case $PR_STATE in
    unchecked|nogh|error)
      case $1 in
        resume) fail "cannot confirm the prepared pull request identity ($PR_WHY): nothing was pushed, the preparation and any signature request or signed tag are kept";;
        *) fail "cannot confirm the pull request identity ($PR_WHY): nothing was pushed";;
      esac;;
  esac
  pr_identity_refuse "$@"
}
# pr_checks_refuse PHASE TEXT, for checks_decide. Checks that were read get the decoder's reason,
# and rejected run evidence also what a workflow must have. Without that, waiting for the checks is no help.
pr_checks_refuse() {
  local line
  [ -z "${PRC_ERROR:-}" ] || fail "$PRC_ERROR. $2"
  case $PRC_STATE in nogh|unreadable|noauth) fail "$2";; esac
  REFUSE_MORE=$2
  if [ -n "${PRC_RUN:-}" ]; then
    line=$(python3 -I "$PR_TOOL" run-name) || line="the documented run-name: line"
    REFUSE_MORE+=". Reason: ${PRC_WHY:-unknown}. Only a workflow with these two lines at the top level can prove a release: \`# qargi-release-checks: [\"JOB\", ...]\` with the names of its required jobs, and \`$line\` ($PR_DOC). If yours lacks them, waiting does not help: add them on $BR (qargi release fix $VER${HOTFIX:+ --hotfix}), push and wait for the new run"
  elif [ -n "${PRC_WHY:-}" ] && ! checks_coverable; then REFUSE_MORE+=". Reason: $PRC_WHY"
  fi
  refuse release-pr-checks verb="release $verb" phase="$1" checks="$PRC_STATE"
}
pr_target() {
  local url
  url=$(jq -er '.repo.url | select(type == "string" and length > 0)' "$af") || fail "${1:-}cannot read the pull request repository"
  PR_REPO=$(python3 -I "$PR_TOOL" repository "$url") || fail "${1:-}cannot identify the pull request repository"
  PR_TARGET="$PR_REPO $PR_BASE $BR"
}
# pr_find HEAD: bind a unique open PR to the expected commit. Query by branch
# without filtering out a second PR into another base. The list holds the pull
# requests of forks too: the decoder leaves them out, refuses two of this
# repository, and refuses a list that fills the limit as truncated.
# pr_find HEAD PREFIX PREVIOUS, after a push that moved the branch from PREVIOUS:
# a PR whose only difference is that it still shows PREVIOUS gives the state
# behind, with its number in PR_LAG. PR_NUM stays empty, so it is no match.
pr_find() {
  local rows answer
  pr_target "${2:-}"
  PR_NUM='' PR_LAG='' PR_WHY='' PR_SCOPE="$PR_TARGET $1 unavailable"
  case $PR_REPO in unsupported-*) PR_STATE=unsupported; return;; esac
  command -v "$GH" >/dev/null 2>&1 || { PR_STATE=nogh PR_WHY="gh is not installed"; return; }
  if ! rows=$(ghq -R "$PR_REPO" pr list --head "$BR" --state open --limit 101 \
      --json number,url,state,baseRefName,headRefName,headRefOid,isCrossRepository,headRepository,headRepositoryOwner </dev/null 2>/dev/null); then
    if [ -n "$rows" ]; then PR_STATE=error PR_WHY="partial pull request response"
    else PR_STATE=unchecked PR_WHY="pull request lookup failed"; fi
    return
  fi
  answer=$(python3 -I "$PR_TOOL" identify "$PR_REPO" "$PR_BASE" "$BR" "$1" "${3:-}" <<<"$rows") || {
    if [ "$?" = 1 ]; then PR_STATE=invalid PR_WHY=${answer:-"invalid pull request response"}
    else PR_STATE=error PR_WHY="pull request decoder failed"; fi
    return
  }
  case $answer in
    nopr) PR_STATE=nopr PR_SCOPE="$PR_TARGET $1 none"; return;;
    behind\ *) PR_STATE=behind PR_LAG=${answer#behind } PR_WHY="wrong pull request head commit"; return;;
  esac
  PR_STATE=found PR_NUM=$answer PR_SCOPE="$PR_TARGET $1 #$answer"
}
# A push may advance an existing PR from the live remote head. Never
# substitute a different PR between approval, preflight and the push.
pr_before_push() {
  pr_find "$1"
  case $PR_STATE in
    unchecked|nogh) PR_PUSH="$PR_TARGET unavailable"; return;;
    invalid|error)
      [ "$RSTATE" != unchecked ] || fail "cannot confirm $BR on origin: nothing was pushed"
      pr_scope_refuse before-push "cannot establish the pull request identity of $BR: $PR_WHY; nothing was pushed";;
  esac
  PR_PUSH="$PR_TARGET ${PR_NUM:-none}${PR_NUM:+ at $1}"
}
# The push address can differ from the repository that will run CI.
# Stream the exact response. Only a successful read and decoder exit 1
# establish bad evidence. Any CLI failure (even after valid output) or
# unexpected decoder exit is an operational error.
pr_head_confirmed() (
  local -a status
  set -o pipefail
  case $PR_REPO in
    github.com/*)
      if ghq api --hostname github.com "repos/${PR_REPO#github.com/}/git/ref/heads/$BR" </dev/null 2>/dev/null |
          python3 -I "$PR_TOOL" github-ref "$PR_REPO" "$BR" "$h" >/dev/null; then
        return 0
      else
        status=("${PIPESTATUS[@]}")
        [ "${status[0]}" = 0 ] && [ "${status[1]}" = 1 ] && return 1
        return 2
      fi;;
    *) return 1;;
  esac
)
pr_lookup_required() {
  [ "$PR_STATE" != error ] || fail "pushed $BR, but $PR_WHY: no pull request was verified"
  [ "$PR_STATE" != nogh ] || fail "pushed $BR, but gh is not installed: open the pull request into master yourself"
  [ "$PR_STATE" != unchecked ] || fail "pushed $BR, but pull request lookup failed: no pull request was verified; check it and plan the push again"
}
# pr_after_push NUMBER PREVIOUS: the PR that was open before the push (empty when
# none was) and the head origin had then. GitHub updates a PR shortly after it
# takes the push. Look again, for 15 seconds at most, only while this same PR
# still shows PREVIOUS. Any other difference refuses at once.
pr_after_push() {
  local old=$1 previous=${2:-} url target=$PR_TARGET pause
  pr_lookup_required
  for pause in 1 2 3 4 5 ''; do
    pr_find "$h" "pushed $BR, but " "${old:+$previous}"
    [ -n "$pause" ] && [ "$PR_STATE" = behind ] && [ "$PR_LAG" = "$old" ] || break
    sleep "$pause"
  done
  [ "$PR_TARGET" = "$target" ] || pr_identity_refuse after-push "pushed $BR, but the pull request target changed"
  pr_lookup_required
  if [ "$PR_STATE" = behind ] && [ "$PR_LAG" = "$old" ]; then
    pr_identity_refuse after-push "pushed $BR, but GitHub still reports pull request #$old at ${previous:0:12}, its head before the push. Nothing else about it changed. Once GitHub shows ${h:0:12}, $([ -n "${CUT:-}" ] && echo "run this again: qargi release push $VER${HOTFIX:+ --hotfix} --plan $PLAN_ARG" || echo "plan the push again: qargi release push $VER${HOTFIX:+ --hotfix}")"
  fi
  if [ "$PR_STATE" = unsupported ]; then echo "pushed $BR; open the pull request into $PR_BASE yourself"; return; fi
  if [ -n "$old" ]; then
    [ "$PR_NUM" = "$old" ] || pr_identity_refuse after-push "pushed $BR, but the identity of pull request #$old changed (${PR_WHY:-$PR_STATE})"
    echo "pushed $BR and updated PR #$PR_NUM: https://$PR_REPO/pull/$PR_NUM (it was open already; its checks run on the new head)"
  else
    [ "$PR_STATE" = nopr ] || pr_identity_refuse after-push "pushed $BR, but the pull request lookup changed (${PR_WHY:-$PR_STATE})"
    local msg="pushed $BR, but could not confirm $BR at $h in $PR_REPO: no pull request was created"
    pr_head_confirmed || {
      [ "$?" = 1 ] || fail "$msg"
      pr_identity_refuse after-push "$msg"
    }
    url=$(cd "$REPO" && ghq -R "$PR_REPO" pr create --base "$PR_BASE" --head "$BR" --title "$PROJ $VER" --body "$KIND $VER" </dev/null) \
      || fail "pushed $BR; gh pr create failed: check the pull request and plan the push again"
    pr_find "$h" "pushed $BR, but "
    case $PR_STATE in
      unchecked|nogh|error) fail "pushed $BR, but could not confirm the identity of the created pull request (${PR_WHY:-$PR_STATE})";;
    esac
    [ "$PR_TARGET" = "$target" ] && [ "$PR_STATE" = found ] && [ "${url,,}" = "https://$PR_REPO/pull/$PR_NUM" ] \
      || pr_identity_refuse after-push "pushed $BR, but could not confirm the identity of the created pull request (${PR_WHY:-$PR_STATE})"
    echo "pushed $BR and opened: $url"
  fi
}
# A fetch can leave a stale tracking ref when the remote branch was deleted.
# Recheck the actual branch and PR after lengthy local work, even on override.
pr_confirm_finish() {
  local expected=$PR_SCOPE msg="cannot confirm $BR at $h here and on origin: nothing was pushed"
  local ref="refs/heads/$BR" local_head
  remote_tip "$BR"
  case $RSTATE in
    found) [ "$RTIP" = "$h" ] || pr_identity_refuse final "$msg";;
    absent) pr_identity_refuse final "$msg";;
    *) fail "$msg";;  # Includes failure to read the origin URL.
  esac
  # Revision lookup can fall back to a tag. Require one direct branch,
  # since for-each-ref also lists descendants and resolves symbolic refs.
  local_head=$(g for-each-ref --format='%(refname) %(objectname) symref=%(symref)' "$ref") || fail "$msg"
  [ "$local_head" = "$ref $h symref=" ] || pr_identity_refuse final "$msg"
  pr_checks
  [ "$PRC_STATE" != invalid ] && [ "$PR_SCOPE" = "$expected" ] \
    || pr_scope_refuse final "the pull request identity changed during finish: nothing was pushed"
  checks_decide final
}
# checks_state -> the state of the checks as the plan shows it, one line: what the plan token binds and the record of a finish keeps. A state that words can cover
# carries its reason, because the words for one reason do not cover another
checks_state() {
  if checks_coverable; then echo "$PRC_STATE${PRC_WHY:+: $PRC_WHY}"; else echo "$PRC_STATE"; fi
}
# workflow_files COMMIT -> the files in the tree of exactly this commit that GitHub would run as workflows, one a line (git quotes a name with special characters).
# Fails when the tree cannot be read
workflow_files() {
  local files
  files=$(GIT_NO_REPLACE_OBJECTS=1 g ls-tree --name-only "$1" -- .github/workflows/) || return 1
  grep -Ei '\.ya?ml"?$' <<<"$files" || [ "$?" = 1 ]
}
# workflows_gone -> the workflow files that master has and the released head does not, one a line
workflows_gone() {
  local was now
  was=$(workflow_files "$(sha_of master)") && now=$(workflow_files "$h") || return 1
  [ -z "$was" ] || grep -vxF -e "$now" <<<"$was" || true
}
# remote_pass_note BRANCH SHA -> empty, unless the record that `verified` counts for BRANCH is a pass at SHA made on another host (it has the member `remote`:
# qargi feature verify --on, or one placed by hand): then the clause a release verb refuses with. Such a run serves feature finish alone (remote_record_ok), never a release
remote_pass_note() {
  local f p
  [ "$(verified "$1")" = "$2 pass" ] || return 0
  f=$(rec "$1"); [ "$(jq -r 'has("remote")' "$f" 2>/dev/null)" = true ] || return 0
  p=$(jq -r '.remote.principal | strings | select(test("^[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}$"))' "$f" 2>/dev/null) || p=''
  echo "the passing run of the whole suite at ${2:0:12} was made on another host (${p:-unnamed}, by qargi feature verify --on), and such a run serves feature finish only, never a release: run the whole suite on this host (qargi release verify $VER${HOTFIX:+ --hotfix})"
}
# local_pass BRANCH -> what `verified` says of BRANCH, only when it is the record of a run of this host: where a release verb needs the pass of this host, a record of a run
# on another host gives nothing (remote_pass_note says so)
local_pass() { local v; v=$(verified "$1"); [ -n "$(remote_pass_note "$1" "${v%% *}")" ] || printf '%s\n' "$v"; }
# checks_coverable -> 0 when words and a local pass can stand in for the checks. Either there was nothing to read: no gh, not signed in, a failed lookup or decoder, no
# adapter for the forge, no CI definition. Or every reported check passed and the head has no workflow, so nothing can prove them (outside). Every other state (an
# unknown one too) was read and is no pass, or is a missing pull request, which a push opens
checks_coverable() { case $PRC_STATE in unreadable|nogh|noauth|unsupported|noci|outside) return 0;; esac; return 1; }
# checks_decide PHASE (plan, apply, resume or final; pr_checks has just read the checks) -> the one decision whether finish goes on with the checks as they are. It
# returns when they passed, or when words can cover their state (checks_coverable) and all of this holds: --ignore-checks has the owner's words, the words were given for this very state (CHECKS_FOR,
# set at the plan and kept in the record of a prepared finish) and the plan in force showed it (CHECKS_SEEN), and the whole suite has a recorded pass at the released head
# (local_pass: of this host), whose tree the merge into master has. Everything else refuses. IGNORED is set when the checks were passed over after the plan. A release that drops workflow
# files of master goes on under the same rule, since a project may give its CI up, but a line of its own names each file, and so does the reason of a state that words cover.
checks_decide() {
  local phase=$1 now what kept again gone line way rn fix="qargi release fix $VER${HOTFIX:+ --hotfix}" suite="qargi release verify $VER${HOTFIX:+ --hotfix}"
  gone=$(workflows_gone) || fail "cannot compare the workflow files of master and of the released head ${h:0:12}: nothing was pushed"
  if [ -n "$gone" ]; then
    while IFS= read -r line; do echo "warning: master has the workflow $line, and the released head ${h:0:12} does not"; done <<<"$gone"
    ! checks_coverable || PRC_WHY+="${PRC_WHY:+; }the released head lacks workflow files that master has: ${gone//$'\n'/, }"
  fi
  now=$(checks_state)
  case $phase in
    plan) CHECKS_FOR=$now CHECKS_SEEN=$now kept="nothing was changed" again="plan the finish again";;
    apply) kept="nothing was merged or pushed" again="plan the finish again";;
    resume) CHECKS_SEEN=$now kept="nothing was pushed, and the signed tag and the preparation are kept" again="run qargi release finish $VER${HOTFIX:+ --hotfix} again";;
    *) kept="nothing was pushed" again="plan the finish again";;
  esac
  if [ "$PRC_STATE" = pass ]; then
    [ "$phase" != plan ] || [ -z "$IGNORE_CHECKS" ] || echo "note: the checks passed, so --ignore-checks changes nothing: the words are not recorded, and they do not cover checks that stop passing before the push"
    return 0
  fi
  what="the checks of the pull request of $BR are $PRC_STATE"
  [ "$phase" != final ] || what="pull request checks are $PRC_STATE at final confirmation"
  case $PRC_STATE in
    nogh) what="gh is needed to read the pull request's checks";;
    noauth) what="gh is not signed in, so the pull request's checks cannot be read (gh auth login)";;
    unsupported) what="qargi cannot read the review and the checks of $BR on this forge";;
    noci) what="the pull request of $BR reports no checks, and there are none to read: ${h:0:12} has no workflow under .github/workflows/";;
    outside) what="every reported check of the pull request of $BR passed, but qargi cannot prove them: ${h:0:12} has no workflow under .github/workflows/";;
    nochecks) what="the pull request of $BR reports no checks, though ${h:0:12} has a workflow under .github/workflows/";;
    nopr) what="there is no pull request for $BR, so no CI ran on it";;
  esac
  what+=": $kept"
  if ! checks_coverable; then
    case $PRC_STATE in
      pending) what+=". Wait for them, then $again";;
      nopr) what+=". Push the branch (qargi release push $VER${HOTFIX:+ --hotfix}), which opens the pull request, and wait for its checks";;
      nochecks) what+=". Wait for them to start. When no workflow runs on a pull request into master, add one that does ($fix), push and wait for its run";;
      *) what+=". Fix and push again ($fix), or run the failed checks again on the forge, then $again"
         [ "$phase" != resume ] || what+=" (once $BR moved, its plan gives the preparation up)";;
    esac
    [ -z "$IGNORE_CHECKS" ] || what+=". --ignore-checks does not cover this: it is only for checks that cannot be read, or that all passed on a head without a workflow"
    pr_checks_refuse "$phase" "$what"
  fi
  # Without an adapter or a workflow there is nothing that could become readable or proven. A preparation then needs a new plan, which takes words.
  case $PRC_STATE:$phase in
    unsupported:resume|noci:resume|outside:resume) way="Prepare the finish again: once $BR moved ($fix), its plan gives this preparation up";;
    unsupported:*|noci:*|outside:*) way='';;
    *) way="Make them readable, then $again";;
  esac
  if [ -z "$IGNORE_CHECKS" ]; then
    if [ "$phase" = resume ]; then what+=". $way (words for --ignore-checks belong to the plan of the preparation)"
    else what+=". ${way:+$way. }To finish all the same: a passing run of the whole suite at this head ($suite), and your own words at a new plan: --ignore-checks \"...\""; fi
    pr_checks_refuse "$phase" "$what"
  fi
  if [ "$now" != "$CHECKS_FOR" ] || [ "$now" != "$CHECKS_SEEN" ]; then
    REFUSE_MORE="$what. The words of --ignore-checks were given while the checks were in another state ($([ "$now" != "$CHECKS_FOR" ] && echo "${CHECKS_FOR:-not recorded}" || echo "$CHECKS_SEEN")) and do not cover this one ($now). $([ "$phase" = resume ] && echo "$way" || echo "Look at the checks, then $again")"
  elif [ "$(local_pass "$BR")" != "$h pass" ]; then
    rn=$(remote_pass_note "$BR" "$h")
    if [ -n "$rn" ]; then REFUSE_MORE="$what. --ignore-checks also needs a passing run of the whole suite on this host at exactly the head that is released, and $rn, then $again"
    else REFUSE_MORE="$what. --ignore-checks also needs a passing run of the whole suite at exactly the head that is released, ${h:0:12}, and none is recorded: run $suite, then $again"; fi
  elif [ -n "$nm" ] && [ "$(g rev-parse -q --verify "$nm^{tree}")" != "$(g rev-parse -q --verify "$h^{tree}" || echo none)" ]; then
    REFUSE_MORE="$what. The passing run of the whole suite was of ${h:0:12}, and the merge into master has another tree (master holds changes that $BR lacks), so what would be released was not tested. Merge master into $BR ($fix), push, run $suite, then $again"
  else
    echo "the checks $([ "$PRC_STATE" = outside ] && echo "passed without a workflow that proves them" || echo "cannot be read")$([ "$phase" != final ] || echo " at final confirmation") ($now); ignored on $([ "$phase" = resume ] && echo "the words recorded at the preparation" || echo "your word"): $IGNORE_CHECKS (the whole suite passed at ${h:0:12}, the head that is released)"
    [ "$phase" = plan ] || IGNORED=1 LOCAL_PASS=$h
    return 0
  fi
  refuse release-pr-checks verb="release $verb" phase="$phase" checks="$PRC_STATE"
}
# checks_audit -> what the audit line adds when the checks were passed over. It names a pass of the whole suite only when checks_decide required one
checks_audit() { [ -z "$IGNORED" ] || echo " checks ignored: $IGNORE_CHECKS (scope: $PR_SCOPE) (reason: ${CHECKS_FOR:-not recorded}${LOCAL_PASS:+; whole suite passed at $LOCAL_PASS})"; }
# GitHub Actions adapter. Keep the host explicit even with GH_HOST set.
# Only decoder exit 1 means rejected evidence. A failed API read can
# leave a complete response, so stop before decoding it.
github_run_proven() {
  local api="repos/${PR_REPO#github.com/}" runs selected run attempt path workflow jobs total page rc
  local list="$api/actions/runs?event=pull_request&head_sha=$h&per_page=100"
  PRC_REASON=''
  runs=$(ghq api --hostname github.com "$list" </dev/null 2>/dev/null) || return 2
  # Forks can add runs of the same commit. Read every page of up to 1000 runs,
  # the most GitHub serves. The decoder refuses a larger total and pages that
  # do not add up to it.
  total=$(jq -r '.total_count | numbers | if . > 1000 then 0 else floor end' <<<"$runs" 2>/dev/null) || total=0
  for ((page = 2; (page - 1) * 100 < ${total:-0}; page++)); do
    runs+=$'\n'$(ghq api --hostname github.com "$list&page=$page" </dev/null 2>/dev/null) || return 2
  done
  # The decoder prints its reason in place of the result when it rejects.
  selected=$(python3 -I "$PR_TOOL" github-run "$PR_REPO" "$PR_BASE" "$BR" "$h" "$PR_NUM" <<<"$runs") || { rc=$?; PRC_REASON=$selected; return "$rc"; }
  read -r run attempt path <<<"$selected" || return 2
  workflow=$(ghq api --hostname github.com "$api/contents/$path?ref=$h" </dev/null 2>/dev/null) || return 2
  jobs=$(ghq api --hostname github.com "$api/actions/runs/$run/attempts/$attempt/jobs?per_page=100" </dev/null 2>/dev/null) || return 2
  PRC_REASON=$(python3 -I "$PR_TOOL" github-jobs "$path" "$PR_REPO" "$h" "$run" "$attempt" <<<"$jobs" 3<<<"$workflow" 4<<<"$1")
}
# The state is rejected when what was read is no evidence of a pass, unreadable when
# there was nothing to read. PRC_RUN marks run evidence that the decoder rejected.
github_checks() {
  local out rc=0 result why files
  out=$(ghq -R "$PR_REPO" pr checks "$PR_NUM" --json name,bucket,link </dev/null 2>&1) || rc=$?
  if result=$(python3 -I "$PR_TOOL" checks "$rc" <<<"$out"); then
    read -r PRC_STATE PRC_PASS PRC_FAIL PRC_PEND why <<<"$result"
    if [[ $result == *$'\n'* ]]; then PRC_LINES=${result#*$'\n'}; fi
    case $PRC_STATE in
      rejected|unreadable)
        [ "$rc" = 0 ] || PRC_ERROR="gh pr checks failed (exit $rc)"
        PRC_WHY=${why:-$PRC_ERROR}
        [ -z "$why" ] || [ -z "$PRC_ERROR" ] || PRC_WHY+=" ($PRC_ERROR)";;
      nochecks) pr_nochecks;;
      candidate)
        if github_run_proven "$out"; then PRC_STATE=pass
        elif rc=$? && files=$(workflow_files "$h") && [ -z "$files" ]; then github_outside "$out"
        else
          if [ "$rc" = 1 ]; then PRC_STATE=rejected PRC_RUN=1
          else PRC_STATE=unreadable PRC_ERROR="CI evidence lookup or decoder failed" PRC_REASON=''; fi
          PRC_WHY="CI run or required jobs not verified for this pull request, target and head${PRC_REASON:+: $PRC_REASON}${PRC_ERROR:+ ($PRC_ERROR)}"
        fi;;
    esac
  elif [ "$?" != 1 ]; then
    PRC_STATE=unreadable PRC_ERROR="pull request checks decoder failed" PRC_WHY=$PRC_ERROR
  else
    case $out in
      *"no checks reported"*) pr_nochecks;;
      *"auth login"*|*"not logged in"*|*"authentication"*) PRC_STATE=noauth;;
      *) PRC_STATE=unreadable PRC_WHY="no valid check results (gh pr checks exit $rc)";;
    esac
    [ "$rc" = 0 ] || [ "$PRC_STATE" = nochecks ] || [ "$PRC_STATE" = noci ] || PRC_ERROR="gh pr checks failed (exit $rc)"
  fi
}
# github_outside ROWS: green checks of a head without a workflow file, so they come from another service or an app and no run of this commit can prove them.
# No workflow says which of them are required, so each one must have passed. A decoder that fails is no pass either. ROWS has one check of each name only, so
# GitHub's combined state of exactly this commit, which counts the checks of every app, decides. Its failed lookup is unreadable, like any other.
github_outside() {
  local result answer rc=0 name=${PR_REPO#github.com/}
  # shellcheck disable=SC2016  # the $ names are variables of the query
  local query='query($owner:String!,$name:String!,$oid:GitObjectID!){repository(owner:$owner,name:$name){object(oid:$oid){... on Commit{oid statusCheckRollup{state
    contexts{totalCount checkRunCountsByState{state count} statusContextCountsByState{state count}}}}}}}'
  if ! result=$(python3 -I "$PR_TOOL" outside <<<"$1"); then
    PRC_STATE=rejected PRC_WHY=${result:-the check list could not be decoded again}
    return 0
  fi
  answer=$(ghq api --hostname github.com graphql -f query="$query" -f owner="${name%%/*}" -f name="${name#*/}" -f oid="$h" </dev/null 2>/dev/null) || rc=$?
  if result=$(python3 -I "$PR_TOOL" combined "$rc" "$h" "$PRC_PASS" <<<"$answer"); then
    read -r PRC_STATE PRC_PASS PRC_FAIL PRC_PEND PRC_WHY <<<"$result"
    case $PRC_STATE in
      outside) PRC_WHY="every reported check passed, and no workflow under .github/workflows/ at the released head can prove them";;
      unreadable) PRC_ERROR=$PRC_WHY;;
    esac
  elif [ "$?" = 1 ]; then PRC_STATE=rejected PRC_WHY="the combined state of the commit proves no pass${result:+: $result}"
  else PRC_STATE=unreadable PRC_ERROR="combined state decoder failed" PRC_WHY=$PRC_ERROR; fi
}
# No checks reported: nothing to read (noci) only when the released commit, not the work
# tree, has no workflow file that GitHub would run. A commit that cannot be read is nochecks.
pr_nochecks() {
  local files
  PRC_STATE=nochecks
  files=$(workflow_files "$h") || return 0
  [ -n "$files" ] || PRC_STATE=noci PRC_WHY="no workflow under .github/workflows/ at the released head"
}
# Only a built-in adapter can establish a pass. Never report checks if the
# identity changed during the read, even on status. While awaiting a
# signature only the two identity reads matter. CI is gated at push.
pr_checks() {
  local before
  PRC_LINES='' PRC_PASS=0 PRC_FAIL=0 PRC_PEND=0 PRC_ERROR='' PRC_RUN=''
  pr_find "$h"
  PRC_STATE=$PR_STATE PRC_WHY=$PR_WHY
  case $PR_STATE in
    error) PRC_STATE=invalid;;
    unchecked) PRC_STATE=unreadable;;
  esac
  [ "$PR_STATE" = found ] || return 0
  before=$PR_SCOPE
  if [ "${1:-}" != identity ]; then
    case $PR_REPO in
      github.com/*) github_checks;;
      *) PRC_STATE=unsupported PRC_WHY="no CI evidence adapter for this repository";;
    esac
  fi
  pr_find "$h"
  if [ "$before" != "$PR_SCOPE" ] || [ "$PR_STATE" != found ]; then
    PRC_STATE=invalid PRC_LINES=''
    case $PR_STATE in
      unchecked|nogh|error) PRC_WHY=$PR_WHY;;
      *) PRC_WHY="pull request identity changed while reading checks";;
    esac
  fi
}
# pr_unpushed -> the advice when the one fault of the pull request is its head, and the branch here only adds commits to the one last seen on origin; nothing otherwise
pr_unpushed() {
  local at
  [ "$PRC_STATE" = invalid ] && [ "$PRC_WHY" = "wrong pull request head commit" ] || return 0
  at=$(remote_was "$BR"); [ -n "$at" ] && [ "$at" != "$h" ] && g merge-base --is-ancestor "$at" "$h" || return 0
  echo ". $BR here is at ${h:0:12}, ahead of origin at ${at:0:12}: push it (qargi release push $VER${HOTFIX:+ --hotfix}) and wait for the checks of the new head"
}
pr_checks_print() {
  local l record
  pr_checks
  if [ "$verb" = status ] && ts_is; then
    record=$(intent_file "$KIND-$VER")
    if [ "$PRC_STATE" = invalid ]; then
      TS_PR_STATUS=unconfirmed
    elif [ "$PR_SCOPE" != "$(jq -r '.ctx.pr_scope // empty' "$record")" ]; then
      if [ "$PR_STATE" = found ] && jq -e --arg h "$h" '.pushed == true and .ctx.head == $h' "$record" >/dev/null; then
        TS_PR_STATUS=replaced PRC_WHY="pull request identity changed since preparation"
      else
        TS_PR_STATUS=unconfirmed PRC_WHY="cannot confirm the prepared pull request identity"
      fi
      PRC_STATE=invalid PRC_LINES=''
    fi
  fi
  echo "pull request scope: $PR_SCOPE"
  case $PRC_STATE in
    invalid) echo "warning: pull request identity refused for $BR ($PRC_WHY)$(pr_unpushed)";;
    rejected) echo "warning: $PRC_WHY (rejected$([ -z "$PRC_RUN" ] || echo "; what a workflow needs: $PR_DOC"))";;
    unsupported) echo "warning: no pull request adapter for this repository";;
    pass) echo "pull request checks of $BR: all passed${PRC_LINES:+ ($PRC_PASS passed)}";;
    failing) echo "pull request checks of $BR: $PRC_FAIL failing, $PRC_PEND pending, $PRC_PASS passed${PRC_WHY:+ ($PRC_WHY)}";;
    pending) echo "pull request checks of $BR: $PRC_PEND pending, $PRC_PASS passed${PRC_WHY:+ ($PRC_WHY)}";;
    nopr) echo "warning: no pull request for $BR, so no CI ran on it (qargi release push $VER${HOTFIX:+ --hotfix})";;
    nochecks) echo "warning: the pull request of $BR reports no checks, though its head has a workflow under .github/workflows/";;
    noci) echo "warning: the pull request of $BR reports no checks, and its head has no workflow under .github/workflows/, so there are none to read";;
    outside) echo "warning: every reported check of $BR passed ($PRC_PASS), but its head has no workflow under .github/workflows/ that could prove them: finish needs your words and a passing release verify at this head";;
    nogh) echo "warning: gh is not installed, so the pull request checks of $BR were not read";;
    noauth) echo "warning: gh is not authenticated, so the pull request checks of $BR were not read (gh auth login)";;
    *) echo "warning: could not read the pull request checks of $BR (${PRC_WHY:-no answer})";;
  esac
  [ -z "$PRC_LINES" ] || while IFS= read -r l; do echo "  check $l"; done <<<"$PRC_LINES"
}
# remote_tag_state TAG -> RTAG (pushed|absent|none|unchecked): does the live origin have the tag? Bounded like remote_tip. Never fails.
remote_tag_state() {
  local out rc=0
  RTAG=unchecked
  g remote get-url origin >/dev/null 2>&1 || { RTAG=none; return 0; }
  command -v timeout >/dev/null 2>&1 || return 0
  out=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote --tags origin "refs/tags/$1" 2>&1) || rc=$?
  [ "$rc" = 0 ] || return 0
  if [ -n "$out" ]; then RTAG=pushed; else RTAG=absent; fi
}
# post_release: for a tag VER that exists, the checklist of what is left after `finish`: the tag on origin, the GitHub release, the assets the
# project records (release.assets; the signed list of the release files and its signature) and the project's own after-steps (release.after_steps: the recorded
# ones, each done or pending). Read-only; what cannot be asked is said, not guessed.
post_release() {
  local tc names='' step n=0 lack
  tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || { lack=$(tag_lack); [ -z "$lack" ] || echo "after the release $VER: not checked: $lack"; return 0; }
  echo "after the release $VER (tag at ${tc:0:7}):"
  remote_tag_state "$VER"
  case $RTAG in
    pushed) echo "  tag $VER: pushed to origin";;
    absent) echo "  tag $VER: NOT on origin (git -C $REPO push origin $VER)";;
    none) echo "  tag $VER: no origin remote";;
    *) echo "  tag $VER: origin not checked";;
  esac
  if g remote get-url origin >/dev/null 2>&1; then
    [ "${GHS_FOR:-}" = "$VER" ] || gh_release_state "$VER"   # tag_checks asked already
    case $GHS in
      found) echo "  GitHub release: published";;
      missing) echo "  GitHub release: MISSING (qargi release publish $VER)";;
      nogh) echo "  GitHub release: not checked (gh is not installed)";;
      noauth) echo "  GitHub release: not checked (gh is not authenticated)";;
      *) echo "  GitHub release: not checked (${GHWHY:-no answer})";;
    esac
    if [ "$GHS" = found ]; then
      names=$(ghq -R "$(repo_slug)" release view "$VER" --json assets --jq '.assets[].name' 2>/dev/null </dev/null) || names='?'
      if [ "$names" = '?' ]; then echo "  assets: not checked (the asset list could not be read)"
      else
        # release.assets entries: {version} replaced, a glob matched by its base name against the names the release has
        python3 -I "$RS" asset-status "$af" "$VER" <<<"$names" 2>/dev/null | sed 's/^/  /' || true
        if sign_configured; then
          if grep -qxF -- "$LISTNAME" <<<"$names"; then echo "  list $LISTNAME: attached"; else echo "  list $LISTNAME: NOT attached to the release"; fi
          if grep -qxF -- "$LISTNAME.sig" <<<"$names"; then echo "  signature $LISTNAME.sig: attached"; else echo "  signature $LISTNAME.sig: UNSIGNED, not attached to the release"; fi
        fi
      fi
    fi
  fi
  while IFS= read -r step; do
    [ -n "$step" ] || continue
    [ "$n" -gt 0 ] || echo "  after-steps (release.after_steps; qargi release step $VER NAME marks one done and never runs it):"
    n=$((n + 1)); echo "    $step"
  done < <(after_steps_list)
  return 0
}

# ---- the cut: one plan and one approval for the whole ceremony (start, push, finish, site); publish is not in it, it has its own plan
# `plan VERSION` prints the plan of every step and ONE token. `plan VERSION --plan T --approved WORDS` records the approval once, with the plan's facts, in
# CUTREC. After that each step is its own verb with `--plan T` alone: the words are the record's (the audit lines carry them), and the step runs only
# when what the cut fixed still holds (cut_why): start when its own plan is the one the cut froze; push when the branch is where start left it;
# finish when the branch is where push left it (the head CI saw), master and the second target are as planned and --keep is as planned; site when the tag
# is the commit finish tagged. publish is outside the cut: what it creates (the notes, the release files, whose hashes exist only after the tag) is shown by
# its own plan, so the cut token is refused for it. A step that no longer matches is refused before anything moves and is run with its own plan and
# approval; the cut records that, and goes on from the new state.
# Every step that ran, by the cut or by its own plan, is recorded in CUTREC (.done.STEP = {at, via, head, commit}); `plan` and `status` show where the cut is.
CUTREC=$DA_STATE/release/$PROJ-$VER.cut.json
CUT=''
cut_get() { jq -r "$1" "$CUTREC" 2>/dev/null; }
# cut_load: sets CUT=1 when --plan names the token of the approved cut of VER and the verb is a step of it; the approval words, the date, --allow-empty-notes
# and --keep are then the cut's. Dies on a token of a cut that is not approved, on a step the cut does not have, on a kind that differs, in a member run or under
# QARGI_NESTED (the words are the owner's), and on a --plan that is not the token of the recorded cut (without --approved: a step's own plan is not a cut's step).
# It also dies when this lead is not the one that approved the cut, when the record names no lead, and when the identity cannot be determined (cut_lead_check).
cut_lead_only() { # WHAT: exit 2 in a member run or under QARGI_NESTED (the lead's, with the owner's words)
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import marshal_refs as m; sys.exit(2 if m.in_member_run() else 0)' "$(dirname "$0")" && [ -z "${QARGI_NESTED:-}" ] \
    || { echo "qargi: $1 is not available in a member run or a nested call: it is the lead's, with the owner's words" >&2; exit 2; }
}
# cut_lead_id [ensure] -> LEAD_ID, the identity of this lead as the marshal resolves it (marshal_store.Ctx: $QARGI_LEAD, else the instance id of this qargi state,
# which is anonymous: every session of this instance is that lead), and LEAD_WHY and LEAD_CODE empty; when it cannot be determined (the identity is not valid, the
# state has no instance id or it moved) LEAD_ID is empty and LEAD_WHY says why (LEAD_CODE names the refusal when the marshal has one). With `ensure` (the approval of
# the cut) the instance id is made when it is missing, for a named lead too, and an anonymous cut records it as its lead; every later step only reads it.
# The approval of the cut records LEAD_ID and every step under the cut must have the same one (cut_load). This binding is defence in depth only: QARGI_LEAD
# is not authenticated, so it stops a confused or handed-over lead, not a hostile one that sets it to the recorded value; a project with no seat keeps that
# gap, and the fence comes with the seat work in 0.3.4.
cut_lead_id() {
  local out
  LEAD_ID='' LEAD_WHY='' LEAD_CODE=''
  if ! out=$(python3 -I -c 'import sys, types; sys.path.insert(0, sys.argv[1]); import marshal_store as m
try: c = m.Ctx(types.SimpleNamespace(state=sys.argv[2], project="", repo="", ttl=0, as_id=None, verb=sys.argv[3]))
except Exception as e: print((getattr(e, "code", None) or "-") + " " + (" ".join(str(e).split()) or type(e).__name__)); sys.exit(1)
print(("anon " if c.anon else "named ") + c.id)' "$(dirname "$0")" "$DA_STATE" "$([ "${1:-}" = ensure ] && echo claim || echo check)" 2>/dev/null); then
    LEAD_CODE=${out%% *}; LEAD_WHY=${out#* }
    [ "$LEAD_CODE" != - ] || LEAD_CODE=''
    [ -n "$out" ] || LEAD_WHY="the marshal could not resolve it"
    return 1
  fi
  case $out in anon\ ?*) LEAD_ID=${out#anon };; named\ ?*) LEAD_ID=${out#named };; *) LEAD_WHY="the marshal gave no identity (this qargi state has no instance id: set QARGI_LEAD, or approve the cut again on this machine)"; return 1;; esac
}
# cut_lead_check: dies unless this lead is the one that approved the cut (the record's .lead.id); nothing has moved yet when it is called
cut_lead_check() {
  local rec own
  own="qargi release $verb $VER$([ "$verb" = site ] || echo "${HOTFIX:+ --hotfix}"), then --plan and --approved"
  rec=$(cut_get '.lead.id // empty')
  if [ -z "$rec" ]; then
    # the cut is approved again only while the release has not begun: with the branch or the tag there, plan --again discards the record and then refuses; with only the record saying start ran, it
    # would plan the cut anew, but the steps after start need the branch, so the message offers the own plan of each step in every state (nothing writes a lead into an existing record)
    if branch_exists "$BR" || g rev-parse -q --verify "refs/tags/$VER" >/dev/null 2>&1 || [ -n "$(cut_get '.done.start // empty')" ]; then
      REFUSE_MORE="the cut record of $VER names no lead (it was approved before a cut was bound to the lead that approved it): nothing was changed. Approving the cut again is not offered, because the release has begun (plan --again would discard the record, and refuses while $BR or the tag $VER exists): this step and every later one is run with its own plan ($own)"
      refuse cut-lead-changed verb="release $verb"
    fi
    REFUSE_MORE="the cut record of $VER names no lead (it was approved before a cut was bound to the lead that approved it): nothing was changed. The cut can be approved again, because the release has not begun (qargi release plan $VER${HOTFIX:+ --hotfix} --again, then --plan and --approved), or this step is run with its own plan ($own)"
    refuse cut-lead-changed verb="release $verb"
  fi
  cut_lead_id || {
    REFUSE_MORE="the lead identity cannot be determined ($LEAD_WHY), so $verb of $VER cannot run under the cut: nothing was changed. The lead that approved the cut runs the step, or this lead asks the owner to approve the step with its own plan ($own)"
    refuse cut-lead-changed verb="release $verb"
  }
  [ "$LEAD_ID" = "$rec" ] || {
    REFUSE_MORE="the cut of $VER was approved under another lead: nothing was changed. That lead runs $verb under the cut, or this lead asks the owner to approve the step with its own plan ($own)"
    refuse cut-lead-changed verb="release $verb"
  }
}
cut_load() {
  local rk
  [ -n "$PLAN_ARG" ] && [ -f "$CUTREC" ] || return 0
  case $verb in start|push|finish|site|publish) ;; *) return 0;; esac
  if ! jq -e --arg t "$PLAN_ARG" '.token == $t' "$CUTREC" >/dev/null 2>&1; then
    [ -n "$APPROVED" ] || die "a cut of $VER is recorded and $PLAN_ARG is not its token: nothing was changed (qargi release plan $VER${HOTFIX:+ --hotfix} shows the cut and its token; a step's own plan takes --approved)"
    return 0
  fi
  [ "$verb" != publish ] || die "the cut $PLAN_ARG of $VER does not cover publish: run publish with its own plan (qargi release publish $VER, then --plan and --approved): its notes and release files are shown by that plan, not by the cut's"
  [ -z "$APPROVED" ] || die "$PLAN_ARG is the token of the whole cut of $VER, whose approval is recorded: run this step with --plan $PLAN_ARG alone (without --approved), or with the token of the step's own plan and --approved"
  [ -n "$(cut_get '.approval.words // empty')" ] || die "the cut $PLAN_ARG of $VER is not approved: qargi release plan $VER${HOTFIX:+ --hotfix} --plan $PLAN_ARG --approved \"...\""
  jq -e --arg s "$verb" '.steps | index($s) != null' "$CUTREC" >/dev/null || die "the cut $PLAN_ARG of $VER has no $verb step (its steps: $(cut_get '.steps | join(", ")')): run $verb with its own plan"
  case $verb in start|push|finish)
    rk=$(cut_get .kind); [ "$rk" = "$KIND" ] || die "the cut $PLAN_ARG is the cut of a $rk of $VER: run it$([ "$rk" = hotfix ] && echo ' with --hotfix' || echo ' without --hotfix')";;
  esac
  cut_lead_only "running a step under the cut of a release (its approval words are the owner's)"
  cut_lead_check
  CUT=1
  APPROVED=$(cut_get .approval.words)
  [ -n "$DATE" ] || DATE=$(cut_get '.date // empty')
  [ -n "$ALLOW_EMPTY" ] || ALLOW_EMPTY=$(cut_get '.allow_empty // empty')
  if [ "$verb" = finish ]; then
    rk=$(cut_get '.keep // empty')
    [ -z "$KEEP" ] || [ -n "$rk" ] || die "the cut $PLAN_ARG was planned without --keep: plan the cut again with --keep, or finish with its own plan"
    KEEP=$rk
  fi
}
# cut_anchor -> the head of the branch where the cut last stood: the latest of .done.fix.head, .done.push.head and .done.start.head (by the sequence number cut_done keeps,
# then the time, then fix over push over start). A commit made on the branch since then is what push has to take under the cut's approval or under its own.
cut_anchor() {
  # shellcheck disable=SC2016  # a jq program
  jq -r '[.done | to_entries[] | select(.key == "fix" or .key == "push" or .key == "start") | select((.value.head // "") != "")
          | {s: (.value.seq // 0), a: (.value.at // ""), p: ({fix: 2, push: 1, start: 0})[.key], h: .value.head}] | sort_by([.s, .a, .p]) | (last // {}) | .h // empty' "$CUTREC" 2>/dev/null
}
# fix_scan ANCHOR HEAD -> FIX_ON (1 when HEAD follows ANCHOR on the first-parent line of the branch, empty when the branch was reset or rewritten), FIX_COMMITS (the commits from ANCHOR
# to HEAD, oldest first) and FIX_OUT (the abbreviated ids of those that change a path outside the .fix_paths of the cut record: a file is matched by its whole name, only the
# directories of .fix_dirs (the fragments directory) by prefix, and a rename counts on both sides; an entry that is a symlink or a gitlink, or whose mode changes, is outside whatever
# its path; a merge is judged by its difference from its first parent). A record with no .fix_paths covers nothing.
fix_scan() {
  local anchor=$1 head=$2 c first
  local -a paths=() ps=() dirs=() dargs=()
  FIX_ON=1 FIX_COMMITS=() FIX_OUT=()
  mapfile -t FIX_COMMITS < <(GIT_NO_REPLACE_OBJECTS=1 g rev-list --first-parent --reverse "$anchor..$head")
  if [ "${#FIX_COMMITS[@]}" -gt 0 ]; then
    first=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse "${FIX_COMMITS[0]}^" 2>/dev/null) || first=''
    [ "$first" = "$anchor" ] || FIX_ON=''
  elif [ "$head" != "$anchor" ]; then FIX_ON=''; fi
  [ -n "$FIX_ON" ] || return 0
  mapfile -t paths < <(jq -r '(.fix_dirs // []) as $d | .fix_paths // [] | .[] | select(. as $p | $d | index($p) | not)' "$CUTREC" 2>/dev/null)
  mapfile -t dirs < <(jq -r '.fix_dirs // [] | .[]' "$CUTREC" 2>/dev/null)
  for c in ${dirs[@]+"${dirs[@]}"}; do dargs+=(--dir "$c"); done
  for c in ${FIX_COMMITS[@]+"${FIX_COMMITS[@]}"}; do
    # diff-tree, not diff: diff is porcelain and honours diff.ignoreSubmodules and submodule.NAME.ignore, which would leave an added or bumped gitlink out; no replace object may
    # change what is judged. A git that fails leaves nothing for the filter to see, so a failure of either side of the pipe counts the commit as outside
    GIT_NO_REPLACE_OBJECTS=1 g diff-tree -r --no-renames --raw -z --ignore-submodules=none "$c^" "$c" | python3 -I "$RL" outside ${dargs[@]+"${dargs[@]}"} ${paths[@]+"${paths[@]}"} >/dev/null
    ps=("${PIPESTATUS[@]}")
    { [ "${ps[0]}" = 0 ] && [ "${ps[1]}" = 0 ]; } || FIX_OUT+=("${c:0:7}")
  done
}
# cut_site_why -> sets CW_CODE, CW_ARGS and CW_TEXT as cut_why does, when the cut approved the push of the site branch (site_push true) and what it covered does not hold now: there is no
# origin to push to (the step is not done without that push, so it stays pending), or the site branch or the push addresses of origin are not the ones the plan showed and the record
# kept (site_branch, site_dest as site_dest spells them, and site_dest_fp, their fingerprint, which is compared). A record that has no site_dest (one that kept only site_origin, the address as the ref journal
# spells it, which does not tell /x/site from /x/site.git) does not cover the push either. Then the cut is planned again, or the step takes its own plan. A plan of `release site`
# of its own, made and approved with no origin, keeps its local-only result.
cut_site_why() {
  local rb rd rfp
  rb=$(cut_get '.site_branch // empty'); rd=$(jq -c 'if (.site_dest | type) == "array" then .site_dest else empty end' "$CUTREC" 2>/dev/null); rfp=$(cut_get '.site_dest_fp // empty')
  site_dest
  CW_ARGS=(step=site)
  if [ "$SD_PUSH" != true ]; then
    CW_CODE=cut-not-covering
    CW_TEXT="the cut approved the push of ${rb:-the site branch} to origin${rd:+ at $(dest_show "$rd")}, and this repository has no origin remote now, so the step stays pending (it is not done without that push; add origin again and run it with the cut's token)"
    return 0
  fi
  site_answers 2>/dev/null && [ "$SITE_ON" = true ] || return 0   # no site step is run when the site is not enabled
  if [ "$rb" != "$SITE_BR" ]; then
    CW_CODE=cut-not-covering
    CW_TEXT="the cut approved the push of ${rb:-a site branch its record does not name} to origin, and site.branch is $SITE_BR now: plan the cut again to approve that branch"
  elif [ -z "$rd" ]; then
    CW_CODE=cut-not-covering
    if jq -e 'has("site_origin")' "$CUTREC" >/dev/null 2>&1; then
      CW_TEXT="the record of the cut keeps origin's address only as the ref journal spells it (site_origin $(cut_get .site_origin): no .git, credentials or trailing /), which does not tell two repositories such as /x/site and /x/site.git apart, and not the exact push addresses (site_dest), so it does not cover the push of $SITE_BR to origin at $SD_SHOW"
    else
      CW_TEXT="the record of the cut does not name the push addresses of origin that the approval covered (site_dest), so it does not cover the push of $SITE_BR to origin at $SD_SHOW"
    fi
  elif [ -z "$rfp" ]; then
    CW_CODE=cut-not-covering
    CW_TEXT="the record of the cut names the push addresses of origin only as its plan showed them (site_dest), not their fingerprint (site_dest_fp), so it does not cover the push of $SITE_BR to origin at $SD_SHOW: plan the cut again"
  elif [ "$rfp" != "$SD_FP" ]; then
    CW_CODE=cut-not-covering
    CW_TEXT="the cut approved the push of $SITE_BR to origin at $(dest_show "$rd"), and a push to origin goes to $SD_SHOW$(dest_alike "$rd" "$SD_DEST") now: plan the cut again to approve that destination"
  else CW_ARGS=()
  fi
}
# cut_push_why STEP -> sets CW_CODE, CW_ARGS and CW_TEXT as cut_why does when the cut has a push step, origin exists, and the push addresses of origin are not the ones
# the cut was planned with (push_dest, as site_dest spells them, and push_dest_fp, their fingerprint, which is compared), or its record does not name them: push and finish push to origin by its name, and the approval covered
# those addresses. Nothing is set otherwise (no origin: finish's own check of the push step and origin says so; release push needs one).
cut_push_why() {
  local p pfp
  jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null 2>&1 && g remote get-url origin >/dev/null 2>&1 || return 0
  p=$(jq -c 'if (.push_dest | type) == "array" then .push_dest else empty end' "$CUTREC" 2>/dev/null); pfp=$(cut_get '.push_dest_fp // empty')
  site_dest
  if [ -z "$p" ]; then
    CW_CODE=cut-not-covering CW_ARGS=(step="$1") CW_TEXT="the record of the cut does not name the push addresses of origin that the approval covered (push_dest), so it does not cover a push to origin at $SD_SHOW: plan the cut again"
  elif [ -z "$pfp" ]; then
    CW_CODE=cut-not-covering CW_ARGS=(step="$1") CW_TEXT="the record of the cut names the push addresses of origin only as its plan showed them (push_dest), not their fingerprint (push_dest_fp), so it does not cover a push to origin at $SD_SHOW: plan the cut again"
  elif [ "$pfp" != "$SD_FP" ]; then
    CW_CODE=cut-not-covering CW_ARGS=(step="$1") CW_TEXT="the cut approved the push to origin at $(dest_show "$p"), and a push to origin goes to $SD_SHOW$(dest_alike "$p" "$SD_DEST") now: plan the cut again to approve that destination"
  fi
}
# rel_task_gate VERB HEAD -> the task checks of the commits of $BR since release start made it. BASE is no measure for them: a merge of $BR into it by hand
# would hide every one. TC_NOSTART: set, and a line of TC_NOTES, when the ref journal has no start of $BR, and BASE is all there is
rel_task_gate() {
  local rp rs from=''
  TC_NOSTART=''
  if [ -f "$DA_STATE/ref-journal.jsonl" ] && rp=$(git_common "$REPO"); then
    rs=$(journal_old_keys "$REPO") || rs='[]'
    from=$(jq -Rr --arg r "$rp" --argjson rs "$rs" --arg b "refs/heads/$BR" --arg v "$KIND:start" "$JOURNAL_REPO_JQ"' fromjson?
      | select(type == "object" and .verb == $v and repo_here($r; $rs) and .ref == $b and (has("remote") | not) and (.new | type) == "string") | .new' \
      "$DA_STATE/ref-journal.jsonl" 2>/dev/null | tail -n 1) || from=''
  fi
  if [[ $from =~ ^[0-9a-f]{40}([0-9a-f]{24})?$ ]]; then
    # the first commit of the branch is start's own, and a check may have failed on it
    from=$(g rev-parse -q --verify "$from^1^{commit}" 2>/dev/null) || fail "the head that release start recorded for $BR is not in the repository, so its task checks cannot be looked at from there; nothing was changed"
  else
    from=$BASE TC_NOSTART="the ref journal has no release start of it, so only the task checks of its commits that $BASE does not have were looked at"
  fi
  task_check_gate "$1" "$from" "$2" "$BR"
  [ -z "$TC_NOSTART" ] || TC_NOTES+="  $BR: $TC_NOSTART"$'\n'
}
# cut_why STEP OWN_TOKEN -> sets CW_CODE (empty when the cut may stand in for this step now; else the refusal code: cut-not-covering, cut-branch-moved), CW_ARGS (the
# fields of that code besides the verb) and CW_TEXT (what is particular: the heads, the sentence step_gate adds to the refusal). It reads what the verb has at that point:
# h and second (push, finish), TC_REPLACED and TC_NOSTART (finish), tc (site).
cut_why() {
  local s=$1 tok=$2 need='' p anchor scope
  CW_CODE='' CW_ARGS=() CW_TEXT='' CW_FIX=''
  case $s in push) need=start;; finish) need="start$(jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null && echo ' push')";; site) need=finish;; esac
  for p in $need; do
    jq -e --arg p "$p" '.done[$p] != null' "$CUTREC" >/dev/null || { CW_CODE=cut-not-covering CW_ARGS=(step="$s") CW_TEXT="the step $p of the cut is not done yet (qargi release plan $VER shows where the cut is)"; return 0; }
  done
  if [ "$s" = push ]; then
    cut_push_why push; [ -z "$CW_CODE" ] || return 0
    case $PR_STATE in
      unchecked|nogh|unsupported)
        CW_CODE=cut-not-covering CW_ARGS=(step=push) CW_TEXT="a branch-only push needs its own plan and approval"
        return 0;;
    esac
  fi
  if [ "$s" = push ] || { [ "$s" = finish ] && [ -n "$PR_TARGET" ] && [[ $need == *push ]]; }; then
    if [ "$PR_TARGET" != "$(cut_get '.pr_target // empty')" ]; then
      CW_CODE=cut-not-covering CW_ARGS=(step="$s") CW_TEXT="the pull request target differs from the cut"
      return 0
    fi
    if [ "$s" = finish ] || [ -n "$(cut_get '.done.push // empty')" ]; then
      scope=$(cut_get '.done.push.pr_scope // empty')
      # A push under this cut that moved origin and then could not confirm the PR left its head in .sent (cut_sent). Its retry takes the recorded PR at that head, while
      # origin is still there. No other head and no other number is taken.
      if [ "$s" = push ] && [ -n "$RTIP" ] && [ "$RTIP" = "$(cut_get '.sent.head // empty')" ]; then
        case $scope in "$PR_TARGET "*" #"*) scope="$PR_TARGET $RTIP #${scope##*#}";; esac
      fi
      if [ "$PR_SCOPE" != "$scope" ]; then
        CW_CODE=cut-not-covering CW_ARGS=(step="$s") CW_TEXT="the pull request identity differs from the push recorded by the cut"
        return 0
      fi
    fi
  fi
  if [ "$s" = push ]; then anchor=$(cut_anchor)   # a fix the lead recorded moves the anchor; push takes the commits since it
  elif jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null; then anchor=$(cut_get '.done.push.head // empty')   # finish needs the head that was pushed, the one CI saw
  else anchor=$(cut_anchor); fi
  case $s in
    start) [ "$tok" = "$(cut_get .start_token)" ] || { CW_CODE=cut-not-covering CW_ARGS=(step=start) CW_TEXT="the plan of start is not the one the cut froze (the head of $BASE, the files it bumps or the date differ)"; };;
    push)
      [ "$h" != "$anchor" ] || return 0
      fix_scan "$anchor" "$h"
      if [ -z "$FIX_ON" ]; then CW_CODE=cut-branch-moved CW_ARGS=(ref="$BR") CW_TEXT="$BR is at ${h:0:7}, which does not follow ${anchor:0:7}, where the cut left it, on the branch's own line: it was reset or rewritten"
      elif [ "${#FIX_OUT[@]}" -gt 0 ]; then
        CW_CODE=cut-fix-outside CW_ARGS=(commits="$(IFS=,; echo "${FIX_OUT[*]}")") CW_TEXT="${#FIX_OUT[@]} of the ${#FIX_COMMITS[@]} commits since ${anchor:0:7} change a path the cut's plan did not name (${FIX_OUT[*]})"
      else CW_FIX=1; fi;;
    finish)
      if [ "$h" != "$anchor" ]; then CW_CODE=cut-branch-moved CW_ARGS=(ref="$BR") CW_TEXT="$BR is at ${h:0:7}, not at ${anchor:0:7} where the cut left it (the head the pull request's checks ran on): something was committed on it"
      elif [ "$(sha_of master)" != "$(cut_get .master_sha)" ]; then CW_CODE=cut-branch-moved CW_ARGS=(ref=master) CW_TEXT="master is at $(sha_of master | cut -c1-7), not at $(cut_get .master_sha | cut -c1-7) where the plan showed it"
      elif [ "$second" != "$(cut_get .second)" ]; then CW_CODE=cut-not-covering CW_ARGS=(step=finish) CW_TEXT="the second merge goes into $second, the plan said $(cut_get .second)"
      elif [ -n "$TC_REPLACED" ]; then CW_CODE=cut-not-covering CW_ARGS=(step=finish) CW_TEXT="the lead replaced a task check of the work in $BR, which the plan of the cut did not show"
      elif [ -n "$TC_NOSTART" ]; then CW_CODE=cut-not-covering CW_ARGS=(step=finish) CW_TEXT="$TC_NOSTART, which the plan of the cut did not show"; fi
      # the cut's push step and the origin remote must agree: finish pushes master, the second target and the tag whenever origin exists, and the plan of a cut with no push step said
      # nothing is pushed (and one with a push step, that they are pushed to origin)
      if [ -z "$CW_CODE" ]; then
        if jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null 2>&1; then
          g remote get-url origin >/dev/null 2>&1 || { CW_CODE=cut-not-covering CW_ARGS=(step=finish) CW_TEXT="the cut was planned with an origin remote (its steps push), and this repository has no origin remote now: finish would push nothing, which is not the plan the approval covered"; }
        elif g remote get-url origin >/dev/null 2>&1; then
          CW_CODE=cut-not-covering CW_ARGS=(step=finish) CW_TEXT="the cut was planned with no origin remote (its plan said nothing is pushed), and this repository has one now: finish would push master, $second and the tag $VER, which the approval did not cover"
        fi
      fi
      # a finish that goes on to the site step does so under the approval of its push: the branch, origin and its address are what the plan showed, before anything is merged, tagged or pushed
      if [ -z "$CW_CODE" ] && jq -e '(.steps | index("site") != null) and (.steps | index("push") != null) and (.site_push == true)' "$CUTREC" >/dev/null 2>&1; then cut_site_why; fi
      # and its push of master, the second target and the tag goes to the push addresses the cut was planned with (after the site's check, which names the site branch)
      [ -n "$CW_CODE" ] || cut_push_why finish;;
    site)
      # the cut approved one site step, and a step that ran is done: its token must not build and push the site of this tag again (after a later release that would put this
      # release back on top of the site and push it). A step that failed or is still pending has no record and is retried under the cut.
      if jq -e '.done.site != null' "$CUTREC" >/dev/null 2>&1; then
        CW_CODE=cut-not-covering CW_ARGS=(step=site)
        CW_TEXT="the site step of the cut is done already ($(jq -r '.done.site | "at " + (.at // "?") + ", via " + (.via // "?") + (if (.commit // "") != "" then ", the tag commit " + .commit[0:7] else "" end)' "$CUTREC")): the cut approved one site step and it ran, so its token does not build and push the site again"
        return 0
      fi
      # a step that failed or is pending is retried under the cut only while no later release has put its site on the branch: once one has, the site of this release would
      # replace it (the commit goes on top and the push is a fast-forward), which is not what the cut showed
      SL_CUR=''
      if site_answers 2>/dev/null && [ "$SITE_ON" = true ]; then site_later; fi
      if [ -n "$SL_CUR" ]; then
        CW_CODE=cut-not-covering CW_ARGS=(step=site)
        CW_TEXT="a later release, $SL_CUR, is on the site branch ($SITE_CONF on $SL_AT records it): the site of $VER would replace it, so the site of $VER takes its own plan and approval, whose plan says so"
        return 0
      fi
      if [ "$(cut_get '.site_push // false')" != true ]; then CW_CODE=cut-not-covering CW_ARGS=(step=site) CW_TEXT="the cut was approved without the push of the site branch (its plan said nothing is pushed, or the repository had no origin then), so its approval does not cover a site step that pushes"; return 0; fi
      if ! jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null 2>&1; then CW_CODE=cut-not-covering CW_ARGS=(step=site) CW_TEXT="the record of the cut says its approval covered the push of the site branch, but it has no push step (a cut that pushes lists one), so the approval does not cover a site step that pushes"; return 0; fi
      cut_site_why; [ -z "$CW_CODE" ] || return 0
      [ "$tc" = "$(cut_get '.done.finish.commit // empty')" ] || { CW_CODE=cut-branch-moved CW_ARGS=(ref="$VER") CW_TEXT="the tag $VER is at ${tc:0:7}, not the commit ($(cut_get '.done.finish.commit // empty' | cut -c1-7)) that the cut's finish tagged"; };;
  esac
}
# step_gate STEP OWN_TOKEN: the check before a step moves anything: its own plan token, or under the cut what cut_why allows (a refusal with the code cut_why found)
step_gate() {
  if [ -z "$CUT" ]; then need_plan "$2"; return 0; fi
  cut_why "$1" "$2"
  if [ -n "$CW_CODE" ]; then
    REFUSE_MORE="the cut $PLAN_ARG does not cover $1 of $VER any more: $CW_TEXT. Nothing was changed. Run this step with its own plan (qargi release $1 $VER${HOTFIX:+ --hotfix}, then --plan and --approved): the cut goes on from where that leaves it"
    case $CW_CODE in
      cut-not-covering)
        refuse cut-not-covering verb="release $1" ${CW_ARGS[@]+"${CW_ARGS[@]}"};;
      cut-branch-moved)
        refuse cut-branch-moved verb="release $1" ${CW_ARGS[@]+"${CW_ARGS[@]}"};;
      cut-fix-outside)
        refuse cut-fix-outside verb="release $1" ${CW_ARGS[@]+"${CW_ARGS[@]}"};;
      *) echo "qargi: defect: cut_why returned the code '$CW_CODE', which step_gate has no refusal for (lib/release.sh): the step $1 of $VER was not run" >&2; exit 70;;
    esac
  fi
  echo "$1 runs under the cut $PLAN_ARG of $VER (approved once, in the words: $APPROVED)"
}
# dry_after_plan STEP TOKEN LABELS -> the end of the plan of a dry run (--dry-run), once the plan and its token line are printed; it ends the verb. Without --plan it says what would
# invalidate the plan (its labels, the words plan_token --basis keeps). With --plan it does what the apply does first: step_gate (the token, or under the cut what cut_why allows), so
# plan-stale names the labels that moved and a cut that no longer covers the step says so; the refusals are printed as the apply would print them, with dry=1 in their detail.
dry_after_plan() {
  if [ -z "$PLAN_ARG" ]; then echo "invalidated by: ${3// /, }"; exit 0; fi
  if [ -z "$CUT" ]; then
    # the plan of --plan was stored when it was shown (plan_token --basis); this plan is not stored in a dry run, so it is put in a scratch state beside a copy of that one: need_plan then
    # names the labels whose lines differ, as it would in the apply
    DRYTMP=$(mktemp -d) || fail "could not make a temporary directory"; mkdir "$DRYTMP/plans"
    [ ! -f "$DA_STATE/plans/$PLAN_ARG.json" ] || cp "$DA_STATE/plans/$PLAN_ARG.json" "$DRYTMP/plans/"
    QARGI_STATE=$DRYTMP python3 -I "$QARGI_TOOL/lib/refusal.py" basis scratch "$2" "$3" < "$PSF" 2>/dev/null || true
    DA_STATE=$DRYTMP step_gate "$1" "$2"
    dry_go
    echo "the plan $2 is the one shown: the apply of $1 would go on"
  else step_gate "$1" "$2"; fi
  case $1 in
    push)
      [ -z "${join:-}" ] || need_free_wt "$BR"
      pk=$(preflight_key); [ -z "$pk" ] || echo "not run in a dry run: the preflight (release.$pk), which the apply runs in a copy of $BR before the push"
      if [ "$PR_STATE" = unsupported ]; then echo "open the pull request on your forge after pushing the branch"
      elif [ "$PR_STATE" = unchecked ] || [ "$PR_STATE" = nogh ]; then echo "not asked in a dry run: gh pr create; pull request lookup failed"
      else echo "not asked in a dry run: gh pr create; the push would update the open pull request of $BR, or open one"; fi;;
  esac
  exit 0
}
# cut_done STEP [HEAD [COMMIT [OWN_PLAN]]]: records that STEP ran (by the cut or by its own plan), when the cut of VER is recorded
cut_done() {
  dry_stop cut_done
  local via=own
  [ -f "$CUTREC" ] || return 0
  [ -z "$CUT" ] || via="cut"
  # seq counts the steps of the record, so what came last is told without the clock (two steps can fall in one second); own_plan, for a push under its own plan, is that plan's token
  # shellcheck disable=SC2016  # a jq program
  json_update "$CUTREC" '.done[$s] = ({at: $t, via: $v, head: $h, commit: $c, seq: ((([.done[] | (.seq // 0)] | max) // 0) + 1)} + (if $o == "" then {} else {own_plan: $o} end) + (if $s == "push" then {pr_scope: $pr} else {} end)) | if $s == "push" then del(.sent) else . end' \
    --arg s "$1" --arg t "$(now)" --arg v "$via" --arg h "${2:-}" --arg c "${3:-}" --arg o "${4:-}" --arg pr "$PR_SCOPE" \
    || echo "note: could not record the step $1 in the cut record $CUTREC" >&2
  audit_log "release:cut-step" "$PROJ $VER $1 via $via plan $(cut_get .token)"
}
# cut_sent HEAD: records that a push under the cut moved the branch on origin to HEAD, before the pull request is confirmed. The step is not done yet. The record lets a
# retry under the cut go on from this head (cut_why), and cut_done drops it once a push is confirmed.
cut_sent() {
  dry_stop cut_sent
  [ -n "$CUT" ] || return 0
  # shellcheck disable=SC2016  # a jq program
  json_update "$CUTREC" '.sent = {head: $h, at: $t}' --arg h "$1" --arg t "$(now)" \
    || echo "note: could not record the pushed head in the cut record $CUTREC" >&2
}
# cut_forge: the cut pushes to a repository without a pull request adapter, so cut_why never lets it stand in for the push
cut_forge() { [[ $(cut_get '.pr_target // empty') == unsupported-* ]]; }
# cut_push_covers -> 0 when the cut would take a push of BR at h now, asked as push does (step_gate); else 1 with the reason on standard output. It moves and records nothing.
cut_push_covers() (
  remote_tip "$BR"; pr_find "$RTIP"
  [ "$PR_STATE" = found ] || [ "$PR_STATE" = unsupported ] || { echo "the open pull request is not confirmed (${PR_WHY:-$PR_STATE})"; exit 1; }
  cut_why push ''
  [ -z "$CW_CODE" ] || { echo "$CW_TEXT"; exit 1; }
)
# cut_next: the next step of the recorded cut, as a command
cut_next() {
  local n tk kind current='' pushed moved why
  [ -f "$CUTREC" ] || return 0
  # Status already gave signing or recovery instructions, even if the cut
  # record is still missing an earlier step.
  if [ "$verb" = status ] && [ -n "$TS_HELD" ] && jq -e '.done.finish == null' "$CUTREC" >/dev/null; then return 0; fi
  n=$(jq -r '. as $r | [.steps[] | select($r.done[.] == null)] | first // empty' "$CUTREC"); tk=$(cut_get .token)
  if [ -z "$n" ]; then echo "the cut $tk of $VER is complete: every step is done (publish is not in the cut: qargi release publish $VER has its own plan, and is not needed when the tag's release workflow publishes the GitHub release)"; return 0; fi
  if [ "$n" = finish ]; then
    # Start can lead straight to a local finish. Push has just looked up
    # the PR. Both still need to check for an owner-signed finish in progress.
    kind=$(cut_get .kind)
    case $verb in
      status) current=1;;
      start|push) ts_held; [ -n "$TS_HELD" ] || current=1;;
    esac
    # Other callers (including a reopened plan) have only the cut record.
    if [ -z "$current" ] || [ "$kind" != "$KIND" ]; then
      echo "for current finish instructions: qargi release status $VER$([ "$kind" = hotfix ] && echo ' --hotfix')"
      return 0
    fi
    # Match cut_why on origin before checking the PR. A local cut has no push step.
    if jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null; then
      if ! g remote get-url origin >/dev/null 2>&1; then
        echo "warning: origin was removed, but the cut requires a push. Review a separate finish plan."
        return 0
      fi
    elif g remote get-url origin >/dev/null 2>&1; then
      echo "warning: origin was added, but the cut covers only a local finish. Review a separate finish plan."
      return 0
    fi
    # The branch moved after its push: finish needs the new head on origin first, whatever plan it gets.
    pushed=$(cut_get '.done.push.head // empty')
    if [ "$verb" = status ] && [ -n "$pushed" ] && [ -n "$h" ] && [ "$h" != "$pushed" ]; then
      moved="$BR is at ${h:0:7}, and the cut last pushed ${pushed:0:7}: finish needs this head on origin and its checks passed"
      if why=$(cut_push_covers 2>/dev/null); then echo "next in the cut $tk: qargi release push $VER${HOTFIX:+ --hotfix} --plan $tk ($moved)"
      else echo "next: qargi release push $VER${HOTFIX:+ --hotfix} (with its own plan and approval. $moved. The cut $tk does not cover this push: ${why:-it cannot be checked})"; fi
      return 0
    fi
    # A push under its own plan updates the scope but leaves the cut's target fixed.
    if jq -e '.done.push != null' "$CUTREC" >/dev/null &&
       { { [ "${PR_STATE:-}" != found ] && [ "${PR_STATE:-}" != unsupported ]; } || [ "${PRC_STATE:-}" = invalid ] ||
         [ -z "$PR_TARGET" ] || [ "$PR_TARGET" != "$(cut_get '.pr_target // empty')" ] ||
         [ -z "$PR_SCOPE" ] || [ "$PR_SCOPE" != "$(cut_get '.done.push.pr_scope // empty')" ]; }; then
      echo "warning: cannot confirm the pull request recorded by the cut. Review a separate finish plan."
      return 0
    fi
    if cut_forge; then
      echo "next in the cut $tk, once the review and the checks on your forge are done: qargi release finish $VER${HOTFIX:+ --hotfix} --ignore-checks \"WORDS\" --plan $tk (WORDS are your own, on the review and the checks: qargi cannot read them there, so it also needs a passing qargi release verify $VER${HOTFIX:+ --hotfix} at this head first)"
      return 0
    fi
  fi
  if [ "$n" = push ] && cut_forge; then
    echo "next: qargi release push $VER${HOTFIX:+ --hotfix} (with its own plan and approval: the repository is not on GitHub.com, so the token of the cut $tk does not cover the push). Then open the pull request into master yourself"; return 0
  fi
  if [ "$n" = site ] && [ "$(cut_get '.site_push // false')" != true ]; then
    echo "next: qargi release site $VER (with its own plan: the cut $tk was approved without the push of the site branch, so its token does not cover it)"; return 0
  fi
  if [ "$n" = site ]; then
    SL_CUR=''; if site_answers 2>/dev/null && [ "$SITE_ON" = true ]; then site_later; fi
    if [ -n "$SL_CUR" ]; then echo "next: qargi release site $VER (with its own plan: a later release, $SL_CUR, is on the site branch, and the site of $VER would replace it, so the token of the cut $tk does not cover it)"; return 0; fi
  fi
  echo "next in the cut $tk: qargi release $n $VER$([ "$n" = site ] || echo "${HOTFIX:+ --hotfix}") --plan $tk"
}
# cut_report: the cut of VER in one block for plan and status (nothing when no cut is recorded)
cut_report() {
  [ -f "$CUTREC" ] || return 0
  echo "cut $(cut_get .token) ($(cut_get .kind) $VER, planned $(cut_get .at), approved $(cut_get '.approval.at // empty') in the words: $(cut_get '.approval.words // empty')):"
  jq -r '. as $r | .steps[] | "  " + . + ": " + (if $r.done[.] != null then "done " + $r.done[.].at + " (" + $r.done[.].via + ($r.done[.].commit | if . != "" then ", " + .[0:7] else "" end) + ")" else "pending" end)' "$CUTREC"
  jq -r 'select(.done.fix != null) | "  fix recorded " + .done.fix.at + " at " + (.done.fix.head[0:7]) + " (inside the cut'"'"'s paths)"' "$CUTREC"
  cut_next
}
# fix_paths_derive -> the paths a fix may change and still go on under the cut's approval, one to a line, from the project's answers: the directory of
# release.changelog.fragments when set, CHANGELOG.md, release.version_file (unless none; default VERSION) and each of release.version_files. docs/ is outside, and so are the
# manual pages (release.man_pages): a page is generated from the code, so a change to it is a change of the code.
fix_paths_derive() {
  {
    jq -r '(.release? // {}).changelog.fragments // empty' "$af"
    echo CHANGELOG.md
    [ "$VFILE" = none ] || echo "$VFILE"
    jq -r '(.release? // {}).version_files // [] | .[]' "$af"
  } | awk 'NF && !seen[$0]++'
}
# fix_record -> `release fix VER --record`, with h the head of BR: a record of fact, lead-only, with no plan, no token and no approval. With a live cut the head must follow the
# cut's anchor on the branch's own line (else cut-branch-moved); the journal is brought up to the head (journal_catchup), so a run prepared before the commits still verifies; and the
# commits since the anchor are judged against the cut's .fix_paths: inside, the cut records `fix` and push goes on under the cut's approval; otherwise nothing is recorded in the cut and
# the notice cut-fix-outside lists them (push then takes its own plan). Exit 0 in every case that wrote the journal. Without a cut it only journals and says nothing of one.
fix_record() {
  local anchor='' live='' n a b
  cut_lead_only "recording a fix"
  if [ -f "$CUTREC" ] && [ -z "$(cut_get '.done.finish // empty')" ]; then live=1; anchor=$(cut_anchor); fi
  if [ -n "$live" ] && [ -n "$anchor" ] && [ "$h" != "$anchor" ]; then
    fix_scan "$anchor" "$h"
    if [ -z "$FIX_ON" ]; then
      REFUSE_MORE="$BR is at ${h:0:7}, which does not follow ${anchor:0:7}, where the cut left it, on the branch's own line: it was reset or rewritten. Nothing was recorded"
      refuse cut-branch-moved verb="release fix" ref="$BR"
    fi
  fi
  if journal_catchup local "refs/heads/$BR" "$h" "$KIND:fix"; then
    n=${#REACH_STEPS[@]}
    if [ "$n" = 0 ]; then echo "journal: already leads to ${h:0:7} on $BR; nothing to add"
    else a=${REACH_STEPS[0]%% *}; b=${REACH_STEPS[n - 1]##* }; echo "journaled $n commit$([ "$n" = 1 ] || echo s) made with git on $BR (${a:0:7}..${b:0:7}): a run prepared before $([ "$n" = 1 ] && echo it || echo them) still verifies"; fi
  else
    echo "note: the journal does not lead to ${h:0:7} on $BR ($REACH_NONE): qargi local verify will refuse a run prepared while $BR was at another commit" >&2
  fi
  [ -n "$live" ] && [ -n "$anchor" ] || return 0
  if [ "$h" = "$anchor" ]; then echo "$BR is where the cut $(cut_get .token) left it (${h:0:7}): nothing new for the cut"; return 0; fi
  fix_scan "$anchor" "$h"
  if [ "${#FIX_OUT[@]}" = 0 ]; then
    cut_done fix "$h"
    echo "inside the cut: ${#FIX_COMMITS[@]} commit$([ "${#FIX_COMMITS[@]}" = 1 ] || echo s) since ${anchor:0:7} change only the paths the cut's plan named: $(
      if cut_forge; then echo "the repository is not on GitHub.com, so push takes its own plan (qargi release push $VER${HOTFIX:+ --hotfix})"
      else echo "push goes on under its approval (qargi release push $VER${HOTFIX:+ --hotfix} --plan $(cut_get .token))"; fi)"
  else
    echo "outside the cut: push will take its own plan (the cut records nothing of these commits; $(IFS=' '; echo "${FIX_OUT[*]}") change a path the cut's plan did not name)"
    notice cut-fix-outside verb="release fix" commits="$(IFS=,; echo "${FIX_OUT[*]}")"
  fi
}
# push_since_cut -> for the plan of push, with a recorded cut that has not finished: the commits since the cut's anchor, and which approval takes them (the cut's, when they stay
# inside its paths, else this plan's own). Nothing without a cut or when the branch is where the cut left it.
push_since_cut() {
  local anchor c
  [ -f "$CUTREC" ] && [ -z "$(cut_get '.done.finish // empty')" ] || return 0
  anchor=$(cut_anchor); [ -n "$anchor" ] && [ "$h" != "$anchor" ] || return 0
  fix_scan "$anchor" "$h"
  if [ -z "$FIX_ON" ]; then echo "warning: $BR is at ${h:0:7}, which does not follow ${anchor:0:7}, where the cut $(cut_get .token) left it, on the branch's own line: it was reset or rewritten, so the cut does not cover this push"; return 0; fi
  echo "commits on $BR since the cut $(cut_get .token) last stood at ${anchor:0:7}: ${#FIX_COMMITS[@]}"
  for c in "${FIX_COMMITS[@]}"; do echo "  $(g log -1 --format='%h %s' "$c")"; done | head -n 30
  if [ "${#FIX_OUT[@]}" = 0 ] && cut_forge; then echo "  all of them change only the paths the cut's plan named, but the repository is not on GitHub.com: the cut does not cover this push, which takes this plan and the owner's own approval"
  elif [ "${#FIX_OUT[@]}" = 0 ]; then echo "  all of them change only the paths the cut's plan named: the push goes on under the cut's approval (--plan $(cut_get .token)); this plan covers them too"
  else echo "  outside the cut's paths: ${FIX_OUT[*]}: the cut does not cover this push; this plan lists every commit above and takes the owner's own approval"; fi
}
cut_load

# ---- release.tag_sign: the owner signs the release tag (release sign-tag), and finish pushes it under a plan of its own ---------------------------------
# With the answer release.tag_sign true, the finish of a release or hotfix goes through four persisted states, kept in one record per release (the intent
# record of gitflow.sh, intent_file KEY, schema 2, KEY being KIND-VERSION) and changed only under the one lock of that release (intent_lock KEY, which
# release sign-tag takes too):
#   prepared        finish, applied with its plan token (or under the approved cut), passed every check, built the merges nm (into master) and ns (into the
#                   second target), recorded them and holds them under refs/qargi/pending/VERSION/master and .../second (made create-only at exactly those
#                   ids), and stopped with exit 4: nothing moved, nothing was tagged or pushed. A finish run again changes nothing and exits 4 again.
#   signed          release sign-tag checked the merges' parents and the local inputs, had the owner sign the tag object of VERSION on nm (lib/owner_sig.py
#                   sign(), namespace git, through lib/release_sign.py sign-tag), wrote it with git mktag, verified it by its object id (verify_object,
#                   through verify-tag), recorded that id, then created refs/tags/VERSION create-only at exactly it. A death between the record and the ref is
#                   repaired by the next sign-tag or finish from the recorded id. A second sign-tag verifies again and changes nothing else.
#                   The same transition from a request (sign-tag --request, then --signature FILE): the request is a field of the prepared record
#                   (.request: kind, payload_sha256, tagger, created, expires, dir, payload_file), not a state; it moves no ref. The signature of it,
#                   made on the owner's signing machine, is taken in by lib/owner_sig.py accept() over the payload rebuilt from the record, and the
#                   tail is the one above (.request keeps used_at).
#   push-attempted  finish showed the resume plan, whose token binds the project, the version, the old and new ids of master and the second target, the
#                   release head, the signed tag's object id, the push address and its fingerprint, the signers digest and key of the current verification,
#                   tag_sign and the options; it needs that token and the owner's words (the preparation token and the cut's are refused). Right before the
#                   push, in this run and under the lock: the release head here and at origin, the pull request's checks, the local inputs, the tag verified
#                   by id against the owner signers as they are now, and at the one push address master and the second target at their expected old ids and
#                   the tag absent. Then the one atomic push of the three refs, each leased to the id it expects.
#   completed       the push address was observed holding the three new ids: the owner receipt ($STATE/release/PROJECT-VERSION.owner.json) gets the
#                   finish entry, the pending refs are removed by exact id, and release_finish_tail does the local steps (it removes the record at its end).
# An uncertain push (a lost answer, a death in push-attempted) is resolved by looking at the push address only: all three new is completed; all old with the tag
# absent may be pushed again under the same resume plan (its token is the same); anything else stops, keeping every ref and the record (push-uncertain). With no
# origin the push is the local moves of release_finish_tail. Inputs that moved before the push (stale) get a plan of their own that removes the pending refs and
# the local tag by exact id and the record, and says that the signed tag object was never pushed; the owner then signs a new preparation. A ref at another id
# than the one recorded (a foreign tag, a pending ref this finish did not make) is never moved or deleted: it is reported and refused.
TS_ON='' TS_PRINCIPAL='' TS_APP='' TAG_OID='' TAG_RCPT='' PT_STATE='' PT_OID='' PT_WHY=''
if jq -e '(.release // {}).tag_sign == true' "$af" >/dev/null 2>&1; then
  # shown only (the tag lines of the plans): printable ASCII, as the text the helpers read from a tag; what signs and verifies reads the answers itself
  TS_ON=1; TS_PRINCIPAL=$(jq -r '.owner.principal // empty | tostring | gsub("[^ -~]"; "?")' "$af"); TS_APP=$(jq -r '.owner.application // empty | tostring | gsub("[^ -~]"; "?")' "$af")
fi
ts_pending() { printf 'refs/qargi/pending/%s/%s\n' "$VER" "$1"; }   # master|second -> the ref that holds the merge until the push
ts_zero() { if [ "$(g rev-parse --show-object-format 2>/dev/null)" = sha256 ]; then printf '%064d\n' 0; else printf '%040d\n' 0; fi; }   # the id a create-only update-ref expects
ts_is() { [ -f "$(intent_file "$KIND-$VER")" ] && [ "$(jq -r '.schema' "$(intent_file "$KIND-$VER")" 2>/dev/null)" = 2 ]; }   # a record of the owner-signed finish
ts_gitdir() { g rev-parse --path-format=absolute --git-common-dir; }
# ts_load -> the values of the record: TS_STATE, m0 rm0 nm s0 rs0 ns tagsha h second KEEP IGNORED IGNORE_CHECKS CHECKS_FOR CHECKS_SEEN LOCAL_PASS rb0 k1 k2 PUSHED PDEST PFP, TS_PREP (the token of the
# preparation plan) and TS_REC (the file)
ts_load() {
  TS_REC=$(intent_file "$KIND-$VER")
  PR_SCOPE=$(jq -r '.ctx.pr_scope // empty' "$TS_REC")
  local v
  v=$(jq -r '[.state, .refs[0].local_old, .refs[0].origin_old, .refs[0].new, .refs[1].local_old, .refs[1].origin_old, .refs[1].new, .refs[2].new, .ctx.head, .ctx.second,
              .ctx.keep, .ctx.ignored, .ctx.ignore_checks, .ctx.checks_for, .ctx.checks_seen, .ctx.local_pass, .ctx.rb0, .ctx.k1, .ctx.k2, (if .pushed then "1" else "" end), .ctx.dest, .ctx.dest_fp, .ctx.prep_token] | map(. // "") | join("\u001f")' "$TS_REC") \
    || fail "the record of the finish of $VER ($TS_REC) cannot be read: nothing was changed"
  IFS=$'\x1f' read -r TS_STATE m0 rm0 nm s0 rs0 ns tagsha h second KEEP IGNORED IGNORE_CHECKS CHECKS_FOR CHECKS_SEEN LOCAL_PASS rb0 k1 k2 PUSHED PDEST PFP TS_PREP <<<"$v"
}
# ts_inputs -> TS_STALE (the inputs that moved since the preparation, one line each) and TS_FOREIGN (refs at an id this finish did not make), for prepared and signed:
# the release head, master and the second target here, the parents of the two merges, the pending refs (one that is missing is made again at its recorded id, the
# repair of a death between the record and the ref, when the merge is still in the repository; with TS_NOREPAIR set, for sign-tag --request and --signature,
# which move no ref of their own, it is one of the inputs that moved), and release.tag_sign
ts_inputs() {
  local r want cur
  TS_STALE='' TS_FOREIGN=''
  [ -n "$TS_ON" ] || TS_STALE+=$'\n'"  release.tag_sign is not true any more"
  [ "$(sha_of "$BR")" = "$h" ] || TS_STALE+=$'\n'"  $BR is at $(sha_of "$BR" | cut -c1-12) here, not at the head ${h:0:12} that was prepared"
  [ "$(sha_of master)" = "$m0" ] || TS_STALE+=$'\n'"  master is at $(sha_of master | cut -c1-12) here, not at ${m0:0:12}"
  [ "$(sha_of "$second")" = "$s0" ] || TS_STALE+=$'\n'"  $second is at $(sha_of "$second" | cut -c1-12) here, not at ${s0:0:12}"
  [ "$(g rev-list --parents -n 1 "$nm" 2>/dev/null)" = "$nm $m0 $h" ] || TS_STALE+=$'\n'"  the merge ${nm:0:12} into master is not a merge of master ${m0:0:12} and $BR ${h:0:12} here"
  [ "$(g rev-list --parents -n 1 "$ns" 2>/dev/null)" = "$ns $s0 $nm" ] || TS_STALE+=$'\n'"  the merge ${ns:0:12} into $second is not a merge of $second ${s0:0:12} and the master merge ${nm:0:12} here"
  for r in master second; do
    want=$nm; [ "$r" = master ] || want=$ns
    cur=$(g rev-parse -q --verify "$(ts_pending "$r")" 2>/dev/null || true)
    if [ -z "$cur" ] && [ -n "${TS_NOREPAIR:-}" ]; then TS_STALE+=$'\n'"  $(ts_pending "$r") is missing (qargi release finish $VER${HOTFIX:+ --hotfix} makes it again at ${want:0:12} while that merge is still here)"
    elif [ -z "$cur" ]; then
      if g cat-file -e "$want^{commit}" 2>/dev/null && g update-ref "$(ts_pending "$r")" "$want" "$(ts_zero)" 2>/dev/null; then
        echo "note: $(ts_pending "$r") was missing (a run was cut off between the record and the ref): made again at the recorded ${want:0:12}" >&2
      else TS_STALE+=$'\n'"  $(ts_pending "$r") is missing and could not be made again at ${want:0:12}"; fi
    elif [ "$cur" != "$want" ]; then TS_FOREIGN+=$'\n'"  $(ts_pending "$r") is at $cur, not at the merge $want this finish recorded"; fi
  done
  if [ "$TS_STATE" = prepared ] && [ -n "$PUSHED" ] && [ -z "$TS_FOREIGN$TS_STALE" ]; then
    ts_pr_scope identity
  fi
}
# ts_tag_here -> TS_TAG: absent, ours (refs/tags/VERSION is the signed object the record names) or foreign (any other id: never moved or deleted)
ts_tag_here() {
  local cur; TS_TAGCUR=''; cur=$(g rev-parse -q --verify "refs/tags/$VER" 2>/dev/null || true)
  if [ -z "$cur" ]; then TS_TAG=absent; elif [ -n "$tagsha" ] && [ "$cur" = "$tagsha" ]; then TS_TAG=ours; else TS_TAG=foreign TS_TAGCUR=$cur; fi
}
ts_foreign_tag() { # -> refused, everything kept: a tag of the release's name that this finish did not make
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  REFUSE_MORE="the tag $VER here is the object $TS_TAGCUR, not the one this finish $([ -n "$tagsha" ] && echo "recorded ($tagsha)" || echo "has signed (none yet)"): it is not this release's, so it is neither used nor deleted. Nothing was changed. Look at it (git -C $(printf '%q' "$REPO") show $VER); when it is not wanted, remove it yourself, then run this again"
  refuse tag-foreign verb="release $verb" tag="$VER"
}
# ts_verify OID -> TS_RCPT, the receipt of lib/owner_sig.py verify_object (through lib/release_sign.py verify-tag) of the tag object OID: an annotated tag of exactly
# VERSION on exactly nm, signed by owner.principal with an owner key listed now in the owner signers file. 1, with TS_VWHY, when it does not verify
ts_verify() {
  local e rc=0
  e=$(mktemp) || fail "could not make a temporary file"
  TS_RCPT=$(python3 -I "$RS" verify-tag --af "$af" --repo "$REPO" --git-dir "$(ts_gitdir)" --oid "$1" --tag "$VER" --target "$nm" 2>"$e") || rc=$?
  TS_VWHY=$(sed -n '1s/^qargi: //p' "$e"); rm -f "$e"
  [ "$rc" = 0 ] && [ -n "$TS_RCPT" ] || return 1
  signers_warn "$TS_RCPT"
}
ts_rcpt() { jq -r "$1 // empty" <<<"$TS_RCPT"; }
# ts_receipt VERB -> the owner receipt of the release, $STATE/release/PROJECT-VERSION.owner.json: the tag (name, object id, target) and, by verb (sign-tag, finish),
# the receipt of its verification (key fingerprint and type, flags, signers path and digest, verification time). It outlives the record of the finish
ts_receipt() {
  local f=$DA_STATE/release/$PROJ-$VER.owner.json cur='{}'
  mkdir -p "$DA_STATE/release"
  [ ! -f "$f" ] || cur=$(cat "$f")
  jq -c --arg p "$PROJ" --arg v "$VER" --arg k "$KIND" --arg o "$tagsha" --arg c "$nm" --arg verb "$1" --argjson r "$TS_RCPT" \
    '{schema: "qargi.release-owner-receipt/1", project: $p, version: $v, kind: $k, tag: {name: $v, object: $o, target: $c}, receipts: ((.receipts // {}) + {($verb): $r})}' <<<"$cur" > "$f.tmp" \
    && mv -f "$f.tmp" "$f" || fail "could not write the owner receipt $f"
}
# ts_addr -> TS_ADDR, origin's one push address (site_dest has read them). The push of a signed release is atomic per receiving repository, so a remote that
# pushes to several is refused (push-dest-multiple)
ts_addr() {
  TS_ADDR=''
  [ "$SD_PUSH" = true ] || return 0
  if [ "${#SD_RAW[@]}" != 1 ]; then
    # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
    REFUSE_MORE="origin pushes to ${#SD_RAW[@]} addresses ($SD_SHOW): the push of an owner-signed release is one atomic push of master, the second target and the tag, and git makes it all or none at one receiving repository only. Nothing was changed. Give origin one push address (git -C $(printf '%q' "$REPO") remote set-url --push origin ADDRESS), then run this again"
    refuse push-dest-multiple verb="release $verb" count="${#SD_RAW[@]}"
  fi
  TS_ADDR=${SD_RAW[0]}
}
# ts_remote -> TS_RM, TS_RS and TS_RT: what the push address TS_ADDR holds now for master, the second target and the tag of the release (empty: absent), asked live
# (git ls-remote, at most QARGI_REMOTE_TIMEOUT seconds; through origin by its name when the address is origin's fetch address, else by the address itself). 1, with
# TS_RWHY, when it cannot be asked
ts_remote() {
  local fa q out rc=0
  TS_RM='' TS_RS='' TS_RT='' TS_RWHY=''
  fa=$(g remote get-url origin 2>/dev/null) || fa=''
  if [ -n "$fa" ] && [ "$TS_ADDR" = "$fa" ]; then q=origin
  else
    [ "$(g ls-remote --get-url "$TS_ADDR" 2>/dev/null)" = "$TS_ADDR" ] || { TS_RWHY="the push address $(dest_spell "$TS_ADDR") cannot be asked as it is (url.*.insteadOf rewrites it for a question)"; return 1; }
    q=$TS_ADDR
  fi
  command -v timeout >/dev/null 2>&1 || { TS_RWHY="there is no timeout command to bound the question to the push address"; return 1; }
  out=$(GIT_TERMINAL_PROMPT=0 timeout "${QARGI_REMOTE_TIMEOUT:-10}" git -C "$REPO" ls-remote "$q" refs/heads/master "refs/heads/$second" "refs/tags/$VER" 2>&1 </dev/null) || rc=$?
  [ "$rc" = 0 ] || { TS_RWHY="the push address $(dest_spell "$TS_ADDR") could not be asked (${out:0:120})"; return 1; }
  TS_RM=$(awk '$2 == "refs/heads/master" {print $1; exit}' <<<"$out")
  TS_RS=$(awk -v r="refs/heads/$second" '$2 == r {print $1; exit}' <<<"$out")
  TS_RT=$(awk -v r="refs/tags/$VER" '$2 == r {print $1; exit}' <<<"$out")
}
ts_seen() { printf 'master %s, %s %s, tag %s' "${TS_RM:-absent}" "$second" "${TS_RS:-absent}" "${TS_RT:-absent}"; }
# ts_observe -> TS_OBS: new (the push address holds the three new ids), old (master and the second target at their old ids, the tag absent) or mixed; fails when the
# address cannot be asked (nothing is assumed)
ts_observe() {
  ts_remote || fail "the push of $VER may have reached origin, and $TS_RWHY: nothing was changed; run qargi release finish $VER${HOTFIX:+ --hotfix} again when it can be asked"
  if [ "$TS_RM" = "$nm" ] && [ "$TS_RS" = "$ns" ] && [ "$TS_RT" = "$tagsha" ]; then TS_OBS=new
  elif [ "$TS_RM" = "$rm0" ] && [ "$TS_RS" = "$rs0" ] && [ -z "$TS_RT" ]; then TS_OBS=old
  else TS_OBS=mixed; fi
}
ts_uncertain() { # -> refused, everything kept (push-uncertain)
  # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
  REFUSE_MORE="the push address $(dest_spell "$TS_ADDR") holds $(ts_seen): the finish of $VER expected either what it pushes (master ${nm:0:12}, $second ${ns:0:12}, tag ${tagsha:0:12}) or what was there before (master ${rm0:-absent}, $second ${rs0:-absent}, no tag). Nothing was changed: every ref here and the record ($TS_REC) are kept. Look at origin; once it holds the three new ids or the three old ones, run qargi release finish $VER${HOTFIX:+ --hotfix} again"
  refuse push-uncertain verb="release finish" tag="$VER"
}
# ts_stale_plan -> the plan that gives up a preparation whose inputs moved (TS_STALE): applied with its token and the owner's words it removes the pending refs and the
# local tag by exact id (a ref at another id is left), and the record; the signed tag object, when there is one, was never pushed. The owner then signs a new one
ts_stale_plan() {
  local tok
  tok=$(printf '%s\n%s\n%s\n' "$PROJ" "$(jq -S -c 'del(.done)' "$TS_REC")" "${TS_STALE#$'\n'}" | plan_token --basis "project:name record:name stale:name" --verb "release finish" --target "$PROJ:$VER")
  echo "the finish of $KIND $VER of $PROJ was prepared ($TS_STATE), and what it was prepared from moved:${TS_STALE}"
  echo "this plan gives that preparation up: it removes $(ts_pending master) (${nm:0:12}) and $(ts_pending second) (${ns:0:12}) where they are at those ids$([ -z "$tagsha" ] || echo ", the tag $VER here where it is the signed object $tagsha") and the record; master, $second and $BR are not touched, nothing is pushed"
  [ -z "$tagsha" ] || echo "the signed tag object $tagsha was never pushed: after this, qargi release finish $VER${HOTFIX:+ --hotfix} prepares again from the current branches and the owner signs the new tag"
  if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi release finish $VER${HOTFIX:+ --hotfix} --plan $tok --approved \"...\")"; exit 0; fi
  if [ -n "$CUT" ]; then REFUSE_MORE="giving up a prepared release takes its own plan: qargi release finish $VER${HOTFIX:+ --hotfix}, then --plan and the owner's words"; refuse cut-not-covering verb="release finish" step=stale-drop; fi
  need_plan "$tok"
  ts_drop
  audit_log "release:finish-drop" "$PROJ $VER${tagsha:+ unpushed signed tag $tagsha}"
  echo "gave up the prepared finish of $VER: the pending refs$([ -z "$tagsha" ] || echo " and the local tag") are removed and the record too$([ -z "$tagsha" ] || echo "; the signed tag object $tagsha was never pushed")"
  echo "next: qargi release finish $VER${HOTFIX:+ --hotfix} (a new plan of the preparation), then the owner signs again"
  exit 0
}
ts_drop() { # removes the pending refs and the local tag only where they are at the recorded ids, then the record
  local r want
  for r in master second; do
    want=$nm; [ "$r" = master ] || want=$ns
    [ "$(g rev-parse -q --verify "$(ts_pending "$r")" 2>/dev/null || true)" != "$want" ] || g update-ref -d "$(ts_pending "$r")" "$want" || fail "could not remove $(ts_pending "$r"): the record is kept"
  done
  ts_tag_here
  [ "$TS_TAG" != ours ] || g update-ref -d "refs/tags/$VER" "$tagsha" || fail "could not remove the tag $VER: the record is kept"
  [ "$TS_TAG" != foreign ] || echo "note: the tag $VER here is the object $TS_TAGCUR, which this finish did not make: it is left as it is" >&2
  ts_request_drop
  intent_clear "$KIND-$VER"
}
# ts_reqdir -> the directory of the signature request of the tag of VERSION (release sign-tag --request); ts_request_drop removes it (the record that names it
# is given up or done: the payload in it fits no preparation that follows)
ts_reqdir() { printf '%s/sign-requests/%s-%s-tag\n' "$DA_STATE" "$PROJ" "$VER"; }
ts_request_drop() { [ ! -e "$(ts_reqdir)" ] || rm -rf -- "$(ts_reqdir)" || echo "qargi: warning: could not remove the signature request $(ts_reqdir)" >&2; }
ts_awaiting() { # -> exit 4: prepared, the owner's signature is awaited
  echo "finish of $KIND $VER of $PROJ is prepared and awaits the owner's signature (release.tag_sign): the merges are held under refs/qargi/pending/$VER/ (master ${nm:0:12}, $second ${ns:0:12}); master, $second and $BR are not moved, and nothing is tagged or pushed"
  if sign_on_host_off; then echo "next: the owner, signed on the owner's signing machine (owner.signing is request): $(ts_sign_cmd "${HOTFIX:+ --hotfix}"); then qargi release finish $VER${HOTFIX:+ --hotfix} shows the plan of the push, which takes its own token and the owner's words"
  else echo "next: the owner, at their own terminal: qargi release sign-tag $VER${HOTFIX:+ --hotfix} --key FILE; or, signed on the owner's signing machine: qargi release sign-tag $VER${HOTFIX:+ --hotfix} --request, then --signature FILE; then qargi release finish $VER${HOTFIX:+ --hotfix} shows the plan of the push, which takes its own token and the owner's words"; fi
  exit 4
}
# ts_prepare -> the end of an approved finish with release.tag_sign (called where the unsigned finish writes its record and tag): the record in state prepared, then the
# pending refs create-only (a pending ref that is there already is not this finish's: refused before the record), then exit 4
ts_prepare() {
  local r want cur z
  [ -z "$PUSHED" ] || ts_addr
  for r in master second; do
    cur=$(g rev-parse -q --verify "$(ts_pending "$r")" 2>/dev/null || true)
    [ -z "$cur" ] || fail "$(ts_pending "$r") exists (at $cur) and no record of a finish of $VER names it: it is not this finish's, so it is left as it is. Nothing was changed; remove it yourself (git -C $(printf '%q' "$REPO") update-ref -d $(ts_pending "$r") $cur) when it is not wanted, then run this again"
  done
  intent_write "$KIND-$VER" "$(jq -nc --arg verb "$KIND:finish" --arg project "$PROJ" --arg name "$VER" --arg kind "$KIND" --argjson pushed "$([ -n "$PUSHED" ] && echo true || echo false)" \
    --arg m0 "$m0" --arg rm0 "$rm0" --arg nm "$nm" --arg s2 "$second" --arg s0 "$s0" --arg rs0 "$rs0" --arg ns "$ns" --arg br "$BR" --arg h "$h" \
    --arg keep "$KEEP" --arg ig "$IGNORED" --arg igc "$IGNORE_CHECKS" --arg igf "$CHECKS_FOR" --arg lp "$LOCAL_PASS" --arg pr "$PR_SCOPE" --arg rb0 "$rb0" --arg k1 "$k1" --arg k2 "$k2" --arg dest "$pdest" --arg dfp "$pfp" --arg pt "$tok" \
    --arg pm "$(ts_pending master)" --arg ps "$(ts_pending second)" \
    '{schema:2, verb:$verb, project:$project, name:$name, kind:$kind, state:"prepared", tag_sign:true, pushed:$pushed,
      refs:[{ref:"refs/heads/master", local_old:$m0, origin_old:$rm0, new:$nm, receipt:{state:"unknown"}}, {ref:("refs/heads/" + $s2), local_old:$s0, origin_old:$rs0, new:$ns, receipt:{state:"unknown"}},
            {ref:("refs/tags/" + $name), local_old:"", origin_old:"", new:"", commit:$nm, receipt:{state:"unknown"}}],
      pending:{master:$pm, second:$ps},
      ctx:{branch:$br, head:$h, second:$s2, keep:$keep, ignored:$ig, ignore_checks:$igc, checks_for:$igf, local_pass:$lp, pr_scope:$pr, rb0:$rb0, k1:$k1, k2:$k2, dest:$dest, dest_fp:$dfp, prep_token:$pt}, done:[]}')"
  z=$(ts_zero)
  for r in master second; do
    want=$nm; [ "$r" = master ] || want=$ns
    g update-ref "$(ts_pending "$r")" "$want" "$z" || fail "could not make $(ts_pending "$r") at $want: the record of the preparation is kept, and qargi release finish $VER${HOTFIX:+ --hotfix} makes it again"
  done
  FC_DROP=''
  audit_log "release:finish-prepare" "$PROJ $VER$(checks_audit)"
  ts_awaiting
}
# ts_token -> TS_TOK, the token of the resume plan: the project, the version, the old and new ids, the release head, the signed tag's id and name, the push
# address and its fingerprint (SD_LINE as it is now), the signers digest and the key of the current verification, tag_sign, the options, and the state of the checks
# this plan shows (the recorded one, checks_seen, once the push reached origin and they are not read again). It does not depend on what the push address holds, so a
# push that was attempted and found not done is sent again under the same token
ts_token() {
  TS_TOK=$(printf '%s\n' "$PROJ" "$VER" "$KIND" "$m0" "$s0" "$h" "$nm" "$ns" "$tagsha" "refs/tags/$VER" "${SD_LINE:-none}" "$(ts_rcpt .signers_sha256)" "$(ts_rcpt .key_fingerprint)" \
    "tag_sign=true" "$KEEP" "$IGNORE_CHECKS" "$rm0" "$rs0" "$PR_SCOPE" "${CHECKS_SEEN:-local}" \
    | plan_token --basis "project:name version:label kind:label master-old:sha second-old:sha head:sha master-new:sha second-new:sha tag:sha tag-ref:ref push-dest:name signers:name key:name tag-sign:label keep:label ignore-checks:name origin-master:sha origin-second:sha pull-request:name checks:name" \
      --verb "release finish" --target "$PROJ:$VER")
}
# A confirmed replacement permits a separate abandonment plan. A failed
# or conflicting lookup cannot authorize either signing or abandonment.
# After a push attempt this is only called once all three old refs are proven.
ts_pr_scope() {
  local prepared=$PR_SCOPE
  pr_checks "$1"
  if [ "$PR_STATE" = found ] && [ "$PRC_STATE" != invalid ] && [ "$PR_SCOPE" != "$prepared" ]; then
    TS_STALE+=$'\n'"  pull request identity changed since preparation from $prepared to $PR_SCOPE"
  elif [ "$PRC_STATE" = invalid ] || [ "$PR_SCOPE" != "$prepared" ]; then
    if [ "$TS_STATE" = prepared ]; then
      pr_scope_refuse resume "cannot confirm the prepared pull request identity (${PRC_WHY:-$PR_STATE}): the preparation and any signature request are kept"
    fi
    pr_scope_refuse resume "the pull request identity changed since preparation: nothing was pushed, and the signed tag and preparation are kept"
  fi
}
# ts_checks -> the release head at origin and the pull request's checks read again (with origin), or the local whole-suite run at the head (without); refused when
# they do not hold (checks_decide: the words of the preparation cover only the state of the checks recorded with them)
ts_checks() {
  if [ -n "$PUSHED" ]; then
    g fetch -q origin || fail "fetch failed: nothing was pushed"
    [ "$(g rev-parse -q --verify "refs/remotes/origin/$BR" 2>/dev/null || true)" = "$h" ] || TS_STALE+=$'\n'"  origin/$BR is not at the head ${h:0:12} that was prepared"
    local prepared=$PR_SCOPE
    ts_pr_scope checks
    [ "$PR_SCOPE" = "$prepared" ] || return 0
    echo "pull request scope: $PR_SCOPE"
    checks_decide resume
  else
    local rn; rn=$(remote_pass_note "$BR" "$h"); rn=${rn:+, and $rn}
    [ "$(local_pass "$BR")" = "$h pass" ] || fail "the repository has no origin, so no CI${rn:-: the whole suite must have a passing run at the head of $BR (qargi release verify $VER${HOTFIX:+ --hotfix})}; nothing was moved"
  fi
}
# ts_resume -> finish of a release whose record is in state signed, push-attempted or completed (see above)
ts_resume() {
  local pout ra rs rt r want
  TS_STALE='' TS_FOREIGN='' TS_ADDR='' TS_OBS=''
  site_dest
  ts_tag_here; [ "$TS_TAG" != foreign ] || ts_foreign_tag
  [ -z "$PUSHED" ] || [ "$SD_PUSH" = true ] || TS_STALE+=$'\n'"  origin was removed since the preparation"
  [ -n "$PUSHED" ] || [ "$SD_PUSH" != true ] || TS_STALE+=$'\n'"  origin was added since the preparation (it had none)"
  [ -z "$PUSHED" ] || [ "$SD_PUSH" != true ] || ts_addr
  case $TS_STATE in
    signed)
      ts_inputs
      [ -z "$TS_FOREIGN" ] || fail "the finish of $VER cannot go on: a ref is not the one it made:$TS_FOREIGN"$'\n'"Nothing was changed, and those refs are left as they are"
      if [ -n "$TS_ADDR" ]; then
        ts_remote || fail "$TS_RWHY: nothing was pushed"
        if [ "$TS_RT" = "$tagsha" ] || [ "$TS_RM" = "$nm" ] || [ "$TS_RS" = "$ns" ]; then ts_uncertain; fi
        [ -z "$TS_RT" ] || ts_uncertain
        [ "$TS_RM" = "$rm0" ] || TS_STALE+=$'\n'"  origin's master is at ${TS_RM:-nothing} at $(dest_spell "$TS_ADDR"), not at ${rm0:-nothing} as when the finish was prepared"
        [ "$TS_RS" = "$rs0" ] || TS_STALE+=$'\n'"  origin's $second is at ${TS_RS:-nothing} at $(dest_spell "$TS_ADDR"), not at ${rs0:-nothing} as when the finish was prepared"
      fi
      [ -n "$TS_STALE" ] || ts_checks;;
    push-attempted|completed)
      if [ -n "$PUSHED" ] && { [ -z "$PFP" ] || [ "$PFP" != "$SD_FP" ]; }; then
        refuse push-recovery-destination verb="release finish"
      fi
      if [ -n "$TS_ADDR" ]; then
        ts_observe
        case $TS_OBS in
          new) ;;
          old) [ "$TS_STATE" = push-attempted ] || ts_uncertain
               ts_inputs; [ -z "$TS_FOREIGN" ] || fail "the finish of $VER cannot go on: a ref is not the one it made:$TS_FOREIGN"$'\n'"Nothing was changed"
               [ -n "$TS_STALE" ] || ts_checks;;
          *) ts_uncertain;;
        esac
      fi;;
  esac
  # the owner's signature, by the tag's object id, against the owner signers file as it is now
  if ! ts_verify "$tagsha"; then
    if [ "$TS_OBS" = new ] || [ "$TS_STATE" = completed ]; then fail "the tag $VER ($tagsha), which origin holds, does not verify against the owner signers file now: $TS_VWHY. Nothing was changed here; the release is pushed: set the owner signers file right, then run this again to do the local steps"; fi
    TS_STALE+=$'\n'"  the signed tag $tagsha does not verify against the owner signers file now: $TS_VWHY"
  fi
  [ -z "$TS_STALE" ] || ts_stale_plan
  ts_token
  echo "finish $KIND $VER of $PROJ: the push of the owner-signed tag (release.tag_sign), state $TS_STATE"
  echo "  tag $VER: the object $tagsha on $nm, signed by $(ts_rcpt .principal) with $(ts_rcpt .key_type) $(ts_rcpt .key_fingerprint) ($(ts_rcpt .note)); verified by its id now against $(ts_rcpt .signers_path) (sha256 $(ts_rcpt .signers_sha256))"
  echo "  master: $m0 -> $nm (the merge of $BR $h)"
  echo "  $second: $s0 -> $ns (the merge of the tagged master commit)"
  if [ -n "$PUSHED" ]; then
    case $TS_OBS in
      new) echo "  push: done already: $(dest_spell "$TS_ADDR") holds master, $second and the tag at the new ids (asked just now); what is left is the local steps";;
      *) echo "  push: one atomic push to origin at $SD_SHOW of master, $second and the tag $VER, each leased: master at ${rm0:-nothing}, $second at ${rs0:-nothing}, the tag absent (asked just now: they are)$([ "$TS_STATE" = push-attempted ] && echo "; an earlier attempt did not reach it")";;
    esac
  else echo "  push: no, master and $second move here (the repository has no origin)"; fi
  echo "  then: master and $second here$([ -n "$KEEP" ] && echo ", $BR kept" || echo ", $BR deleted")$([ -n "$PUSHED" ] && [ -z "$KEEP" ] && [ -n "$rb0" ] && echo " here and on origin"); the owner receipt $DA_STATE/release/$PROJ-$VER.owner.json"
  echo "  this plan is the push's own: the token of the preparation and the cut's do not cover it"
  if [ -n "$CUT" ] || [ -z "$APPROVED" ]; then echo "plan token: $TS_TOK   (apply with: qargi release finish $VER${HOTFIX:+ --hotfix} --plan $TS_TOK --approved \"...\")"; fi
  [ -n "$CUT" ] || [ -n "$APPROVED" ] || exit 0
  if [ -n "$CUT" ]; then
    REFUSE_MORE="the push of an owner-signed release takes the plan finish shows after the signature (qargi release finish $VER${HOTFIX:+ --hotfix}), its own token and the owner's words; the cut covered the preparation only. Nothing was pushed"
    refuse cut-not-covering verb="release finish" step=signed-push
  fi
  if [ -n "$TS_PREP" ] && [ "${PLAN_ARG:-}" = "$TS_PREP" ]; then
    REFUSE_MORE="$PLAN_ARG is the token of the preparation, which covered the merges and the stop before the signature, never the push of the signed tag: show the plan of the push (qargi release finish $VER${HOTFIX:+ --hotfix}) and apply it with its own token. Nothing was pushed"
    refuse plan-stale moved=signed-tag token="$TS_TOK"
  fi
  need_plan "$TS_TOK"
  if [ -n "$PUSHED" ] && [ "$TS_OBS" != new ]; then pr_confirm_finish; fi
  [ "$TS_TAG" != absent ] || g update-ref "refs/tags/$VER" "$tagsha" "$(ts_zero)" || fail "could not make the tag $VER at $tagsha: nothing was pushed"
  if [ -n "$PUSHED" ] && [ "$TS_OBS" != new ]; then
    PDEST=$SD_DEST PFP=$SD_FP
    push_dest_held "$SD_DEST" "$SD_FP" "master, $second and the tag $VER" || fail "nothing was pushed; the signed tag and the preparation are kept"
    push_journal_url ${SD_RAW[@]+"${SD_RAW[@]}"}
    intent_update "$KIND-$VER" '.state = "push-attempted" | .ctx.ignored = $ig | .ctx.checks_seen = $cs | .ctx.local_pass = $lp | .ctx.dest = $d | .ctx.dest_fp = $f | .expect = {address: $a, master: $m, second: $s, tag: ""}' \
      --arg ig "$IGNORED" --arg cs "$CHECKS_SEEN" --arg lp "$LOCAL_PASS" --arg d "$SD_DEST" --arg f "$SD_FP" --arg a "$(dest_spell "$TS_ADDR")" --arg m "$rm0" --arg s "$rs0"
    prc=0; pout=$(g push --porcelain --no-progress --atomic --no-follow-tags --force-with-lease="refs/heads/master:$rm0" --force-with-lease="refs/heads/$second:$rs0" \
      --force-with-lease="refs/tags/$VER:" origin "$nm:refs/heads/master" "$ns:refs/heads/$second" "$tagsha:refs/tags/$VER") || prc=$?
    ra=$(push_receipt "$pout" refs/heads/master "$rm0" "$nm"); rs=$(push_receipt "$pout" "refs/heads/$second" "$rs0" "$ns"); rt=$(push_receipt "$pout" "refs/tags/$VER" "" "$tagsha")
    intent_update "$KIND-$VER" '.refs[0].receipt = $a | .refs[1].receipt = $b | .refs[2].receipt = $c' --argjson a "$ra" --argjson b "$rs" --argjson c "$rt"
    if [ "$prc" != 0 ]; then
      [ -z "$pout" ] || printf '%s\n' "$pout" >&2
      fail "the push of $VER reported a failure, and origin may hold it anyway (an answer can be lost): master and $second here were not moved, and the signed tag and the record are kept. Run qargi release finish $VER${HOTFIX:+ --hotfix} again: it asks the push address first, and completes the finish, sends the same push again under the same plan, or stops"
    fi
    ts_observe
    [ "$TS_OBS" = new ] || fail "the push of $VER reported success, and the push address holds $(ts_seen): nothing was moved here, and the signed tag and the record are kept; run qargi release finish $VER${HOTFIX:+ --hotfix} again"
  fi
  [ "$TS_STATE" = completed ] || intent_update "$KIND-$VER" '.state = "completed"'
  ts_receipt finish
  need_free master "$second"; [ -n "$KEEP" ] || [ -n "$(wt_of "$BR")" ] || need_free "$BR"   # the tail keeps a worktree with changes, and its branch
  for r in master second; do
    want=$nm; [ "$r" = master ] || want=$ns
    [ "$(g rev-parse -q --verify "$(ts_pending "$r")" 2>/dev/null || true)" != "$want" ] || g update-ref -d "$(ts_pending "$r")" "$want" || echo "qargi: warning: could not remove $(ts_pending "$r")" >&2
  done
  ts_request_drop
  release_finish_tail
}
# ts_finish -> release finish when the record of an owner-signed finish of VERSION exists (under its lock)
ts_finish() {
  ts_load
  [ "$BR" = "$(jq -r '.ctx.branch' "$TS_REC")" ] || fail "the record $TS_REC is of the branch $(jq -r '.ctx.branch' "$TS_REC"), not $BR: nothing was changed"
  case $TS_STATE in
    prepared)
      ts_tag_here; [ "$TS_TAG" = absent ] || ts_foreign_tag
      ts_inputs
      [ -z "$TS_FOREIGN" ] || fail "the prepared finish of $VER cannot go on: a ref is not the one it made:$TS_FOREIGN"$'\n'"Nothing was changed, and those refs are left as they are"
      [ -z "$TS_STALE" ] || ts_stale_plan
      ts_awaiting;;
    signed|push-attempted|completed) ts_resume;;
    *) fail "the record $TS_REC has the state '$TS_STATE', which is none of prepared, signed, push-attempted and completed: nothing was changed";;
  esac
}
# ts_sign -> release sign-tag (under the lock of the release; the verb's checks are done). SIGN_WAY is where the signed tag object comes from: key (--key FILE,
# signed here by lib/owner_sig.py sign()), request (--request: the request the owner signs on their signing machine; it signs nothing and moves no ref, and the
# state stays prepared) or signature (--signature FILE: the owner's signature of that request, taken in by lib/owner_sig.py accept()). The three share the checks
# before (ts_sign_checks); key and signature share the tail from git mktag on (ts_sign_tail), the one signed transition
ts_sign() {
  ts_load
  [ "$BR" = "$(jq -r '.ctx.branch' "$TS_REC")" ] || fail "the record $TS_REC is of the branch $(jq -r '.ctx.branch' "$TS_REC"), not $BR: nothing was signed"
  case $TS_STATE in
    prepared) ;;
    signed)
      case $SIGN_WAY in
        request) fail "the tag $VER of $PROJ is signed already (the object $tagsha): no request is written. next: qargi release finish $VER${HOTFIX:+ --hotfix} (the plan of the push, its own token and the owner's words)";;
        signature) ts_accept_signed;;
      esac
      ts_signed_again;;
    *) [ "$SIGN_WAY" != signature ] || fail "the owner signature is refused [sign-request-used]: the finish of $VER is past the signature (state $TS_STATE): a request is used once, and nothing was changed; run qargi release finish $VER${HOTFIX:+ --hotfix}"
       fail "the finish of $VER is past the signature (state $TS_STATE): nothing is signed; run qargi release finish $VER${HOTFIX:+ --hotfix}";;
  esac
  [ "$SIGN_WAY" != signature ] || ts_accept_precheck
  ts_sign_checks
  ts_sign_lines
  case $SIGN_WAY in
    key) ts_sign_key;;
    request) ts_request;;
    signature) ts_accept;;
  esac
}
# ts_signed_again -> exit 0: the finish is signed already; its tag object is verified again by its id, and the tag ref that a cut-off run had not made is made
ts_signed_again() {
  ts_tag_here; [ "$TS_TAG" != foreign ] || ts_foreign_tag
  ts_verify "$tagsha" || fail "the tag object $tagsha that was signed for $VER does not verify by its id now: $TS_VWHY. Nothing was changed; qargi release finish $VER${HOTFIX:+ --hotfix} offers to give the preparation up"
  [ "$TS_TAG" = ours ] || g update-ref "refs/tags/$VER" "$tagsha" "$(ts_zero)" || fail "could not make the tag $VER at $tagsha"
  echo "the tag $VER of $PROJ is signed already: the object $tagsha, verified again by its id ($(ts_rcpt .key_fingerprint), $(ts_rcpt .note))$([ "$TS_TAG" = ours ] || echo "; the tag ref, which a cut-off run had not made, is made now")"
  echo "next: qargi release finish $VER${HOTFIX:+ --hotfix} (the plan of the push, its own token and the owner's words)"
  exit 0
}
# ts_sign_checks -> what holds before a tag is signed, asked for or taken in: no tag of the release's name (tag-foreign), the inputs of the preparation where they were
# (for --request and --signature a missing pending ref is not made again: it moved), the origin as it was prepared and its one push address (TS_ADDR). A refusal names
# what moved; for --signature it is sign-request-stale, and the signature is not used
ts_sign_checks() {
  local what="nothing was signed" code=''
  case $SIGN_WAY in request) what="no request was written";; signature) what="nothing was signed or recorded, and the signature is not used"; code="the owner signature is refused [sign-request-stale]: ";; esac
  TS_ADDR=''
  ts_tag_here; [ "$TS_TAG" = absent ] || ts_foreign_tag
  TS_NOREPAIR=''; [ "$SIGN_WAY" = key ] || TS_NOREPAIR=1
  ts_inputs
  [ -z "$TS_FOREIGN" ] || fail "the prepared finish of $VER cannot be signed: a ref is not the one it made:$TS_FOREIGN"$'\n'"${what^}, and those refs are left as they are"
  [ -z "$TS_STALE" ] || fail "${code}what the finish of $VER was prepared from moved:$TS_STALE"$'\n'"${what^}. qargi release finish $VER${HOTFIX:+ --hotfix} shows the plan that gives the preparation up; then prepare again"
  site_dest
  [ -z "$PUSHED" ] || [ "$SD_PUSH" = true ] || fail "${code}the finish of $VER was prepared with an origin, and the repository has none now: $what"
  [ -n "$PUSHED" ] || [ "$SD_PUSH" != true ] || fail "${code}the finish of $VER was prepared with no origin, and the repository has one now: $what; qargi release finish $VER${HOTFIX:+ --hotfix} offers to give the preparation up"
  [ -z "$PUSHED" ] || ts_addr
}
# ts_sign_lines -> TS_DIR, a new temporary directory, and TS_LF, the file in it with the lines shown with what is signed: the project, the target, the two merges
# and where the push goes
ts_sign_lines() {
  TS_DIR=$(mktemp -d) || fail "could not make a temporary directory"
  TS_LF=$TS_DIR/lines
  {
    echo "project $PROJ, $KIND $VER"
    echo "target $nm (the master merge commit)"
    echo "merge into master: parents master $m0 and $BR $h"
    echo "merge into $second $ns: parents $second $s0 and $nm"
    if [ -n "$PUSHED" ]; then echo "push to origin at $(dest_spell "$TS_ADDR"): master, $second and the tag in one atomic push, under the push's own plan"
    else echo "no push: the repository has no origin; master and $second move here under the push's own plan"; fi
  } > "$TS_LF"
}
# ts_sign_key -> release sign-tag --key FILE: the owner signs here, at their own terminal (lib/owner_sig.py sign() through release_sign.py sign-tag), then the tail
ts_sign_key() {
  local tagger rc=0
  tagger=$(g var GIT_COMMITTER_IDENT) || { rm -rf "$TS_DIR"; fail "git has no committer identity (user.name and user.email) for the tagger of $VER: nothing was signed"; }
  TS_RCPT=$(python3 -I "$RS" sign-tag --af "$af" --repo "$REPO" --key "$SIGNKEY" --target "$nm" --tag "$VER" --tagger "$tagger" --lines "$TS_LF" --out "$TS_DIR/tag") || rc=$?
  if [ "$rc" != 0 ]; then rm -rf "$TS_DIR"; [ "$rc" != 2 ] || exit 2; fail "nothing was signed or recorded: the finish of $VER stays prepared"; fi
  ts_sign_tail "$TS_DIR/tag" ''
}
# ts_request -> release sign-tag --request: the request the owner signs on their signing machine (release_sign.py tag-request: the payload, the tag object without
# its signature, and the request file beside it, in ts_reqdir), recorded as .request of the record ({kind, payload_sha256, tagger, created, expires, dir,
# payload_file}). The state stays prepared, no ref moves and nothing is signed. An open request is shown again as it is (the same tagger and bytes; a missing
# file is written again); --renew, or a request past its expiry, makes a new one, whose tagger time is after the old one's, so the old signature fits nothing
ts_request() {
  local tagger out rc=0 d psha pf
  tagger=$(g var GIT_COMMITTER_IDENT) || { rm -rf "$TS_DIR"; fail "git has no committer identity (user.name and user.email) for the tagger of $VER: no request was written"; }
  d=$(ts_reqdir)
  out=$(python3 -I "$RS" tag-request --af "$af" --repo "$REPO" --git-dir "$(ts_gitdir)" --record "$TS_REC" --dir "$d" --tagger "$tagger" --lines "$TS_LF" \
    --push-to "$(if [ -n "$TS_ADDR" ]; then dest_spell "$TS_ADDR"; else echo none; fi)" ${RENEW:+--renew}) || rc=$?
  rm -rf "$TS_DIR"
  if [ "$rc" != 0 ]; then [ "$rc" != 2 ] || exit 2; fail "no request was written or recorded: the finish of $VER stays prepared"; fi
  intent_update "$KIND-$VER" '.request = $r' --argjson r "$(jq -c 'del(.show, .reused)' <<<"$out")"
  psha=$(jq -r .payload_sha256 <<<"$out"); pf=$(jq -r .payload_file <<<"$out")
  [ "$(jq -r .reused <<<"$out")" = true ] || audit_log "release:sign-request" "$PROJ $VER payload $psha"
  jq -r '.show[]' <<<"$out"
  if [ "$(jq -r .reused <<<"$out")" = true ]; then echo "the signature request of the tag $VER of $PROJ is open already, shown again as it was written: $d"
  else echo "the signature request of the tag $VER of $PROJ is written: $d"; fi
  echo "  $pf            the payload: exactly the bytes to sign, sha256 $psha"
  echo "  $pf.request    what the checker on the signing machine reads (not signed)"
  echo "  open until $(jq -r .expires <<<"$out"); nothing was signed, moved or pushed, and the finish of $VER stays prepared"
  echo "copy it to the signing machine, with the copy started there and agent forwarding off: scp -o ForwardAgent=no -r HOST:$(printf '%q' "$d") ."
  echo "check and sign it there: qargi-sign-check sign $(basename "$d") --remote URL --key STUB (it ends with ssh-keygen -Y sign -f STUB -n git $pf); copy $pf.sig back"
  echo "next: qargi release sign-tag $VER${HOTFIX:+ --hotfix} --signature FILE (the $pf.sig the owner made)"
}
# ts_accept_precheck -> the record has an open request (sign-request-none, sign-request-expired) and FILE is one signature file (sig-armor, sig-malformed,
# sig-kind): before anything else is looked at
ts_accept_precheck() {
  local rc=0
  python3 -I "$RS" tag-accept --af "$af" --repo "$REPO" --record "$TS_REC" --signature "$SIGFILE" --precheck || rc=$?
  [ "$rc" = 0 ] || { [ "$rc" != 2 ] || exit 2; fail "nothing was signed or recorded: the finish of $VER stays prepared"; }
}
# ts_accept_signed -> the finish is signed already: FILE must make the signed tag object the record names (the same signature taken in again), else sign-request-used
ts_accept_signed() {
  local rc=0
  python3 -I "$RS" tag-accept --af "$af" --repo "$REPO" --record "$TS_REC" --signature "$SIGFILE" --signed "$tagsha" >/dev/null || rc=$?
  [ "$rc" = 0 ] || { [ "$rc" != 2 ] || exit 2; fail "nothing was changed: the finish of $VER stays signed with the object $tagsha"; }
}
# ts_accept -> release sign-tag --signature FILE: the owner's signature of the open request, made elsewhere (release_sign.py tag-accept: the payload rebuilt from
# the record, then lib/owner_sig.py accept()), then the tail, as with --key
ts_accept() {
  local rc=0 arc
  arc=$(python3 -I "$RS" tag-accept --af "$af" --repo "$REPO" --record "$TS_REC" --signature "$SIGFILE" --out "$TS_DIR/tag") || rc=$?
  if [ "$rc" != 0 ]; then rm -rf "$TS_DIR"; [ "$rc" != 2 ] || exit 2; fail "nothing was signed or recorded: the finish of $VER stays prepared"; fi
  ts_sign_tail "$TS_DIR/tag" "$arc"
}
# ts_sign_tail FILE RECEIPT -> the signed transition, whichever way the signed tag object FILE came: git mktag, the object verified by its id, recorded (state signed;
# with RECEIPT, accept()'s receipt of a request, .request gets used_at and the owner receipt the origin request and the payload's sha256), the owner receipt, then
# refs/tags/VERSION made create-only
ts_sign_tail() {
  local oid psha=''
  oid=$(g mktag < "$1") || { rm -rf "$TS_DIR"; fail "git mktag refused the signed tag object: nothing was recorded"; }
  rm -rf "$TS_DIR"
  ts_verify "$oid" || fail "the tag object $oid just signed does not verify by its id: $TS_VWHY. Nothing was recorded"
  [ "$(ts_rcpt .object_id)" = "$oid" ] || fail "the verification names another object than $oid: nothing was recorded"
  tagsha=$oid
  if [ -n "$2" ]; then
    psha=$(jq -r '.payload_sha256' <<<"$2")
    TS_RCPT=$(jq -c --argjson a "$2" '. + {origin: $a.origin, payload_sha256: $a.payload_sha256, note: ($a.note // .note)}' <<<"$TS_RCPT")
  fi
  intent_update "$KIND-$VER" '.state = "signed" | .refs[2].new = $o | .tag = {object: $o, key_fingerprint: $k, signers_sha256: $s, verified_at: $t} | if $u == "" then . else .request.used_at = $u end' \
    --arg o "$oid" --arg k "$(ts_rcpt .key_fingerprint)" --arg s "$(ts_rcpt .signers_sha256)" --arg t "$(ts_rcpt .verified_at)" --arg u "${psha:+$(now)}"
  ts_receipt sign-tag
  g update-ref "refs/tags/$VER" "$oid" "$(ts_zero)" || fail "the signed tag is recorded ($oid), and the tag ref $VER could not be made create-only (a tag of that name appeared): run qargi release sign-tag $VER${HOTFIX:+ --hotfix} again"
  audit_log "release:sign-tag" "$PROJ $VER $oid $(ts_rcpt .key_fingerprint)${psha:+ by request $psha}"
  echo "signed: the tag $VER of $PROJ is the object $oid on $nm ($(ts_rcpt .key_type) $(ts_rcpt .key_fingerprint), $(ts_rcpt .note))${psha:+, from the signed request (payload sha256 $psha)}, verified by its id; nothing was pushed or moved"
  echo "next: qargi release finish $VER${HOTFIX:+ --hotfix} (the plan of the push, its own token and the owner's words)"
}
# ts_held -> TS_HELD and TS_HELDREC: the state of an owner-signed finish of VERSION (release or hotfix) that is still on its way (prepared, signed, push-attempted
# or completed, with its record), else empty
ts_held() {
  local k f st
  TS_HELD='' TS_HELDREC='' TS_HELDKIND=''
  for k in release hotfix; do
    f=$(intent_file "$k-$VER"); [ -f "$f" ] || continue
    st=$(jq -r 'select(.schema == 2) | .state // empty' "$f" 2>/dev/null) || st=''
    case $st in prepared|signed|push-attempted|completed) TS_HELD=$st TS_HELDREC=$f TS_HELDKIND=$k; return 0;; esac
  done
}
# tag_owner_check VERB -> the tag of VERSION as the steps after finish take it (assets, sign, site, publish). Refused while an owner-signed finish of VERSION is
# prepared, signed and not pushed, or its push attempted: the tag is not released. With release.tag_sign, TAG_OID is the id of the tag object refs/tags/VERSION
# names, read with replace objects off (GIT_NO_REPLACE_OBJECTS, exported for the rest of the verb): it must be an annotated tag, the object the owner receipt
# records when there is one (tag-foreign), and verify by its id now as the owner's signed tag of VERSION on its commit (lib/owner_sig.py verify_object through
# release_sign.py verify-tag, against the owner signers file as it is now); TAG_RCPT is that verification. Without release.tag_sign TAG_OID stays empty and the
# tag is taken by its commit
tag_owner_check() {
  local nm f rt
  TAG_OID='' TAG_RCPT=''
  ts_held
  case $TS_HELD in
    prepared|signed|push-attempted)
      fail "the owner-signed finish of $VER is $(ts_state_words "$TS_HELD") (its record: $TS_HELDREC): the tag is not released, so release $1 does not use it. Nothing was changed. Run qargi release finish $VER$([ "$TS_HELDKIND" = release ] || echo " --hotfix") to go on";;
  esac
  [ -n "$TS_ON" ] || return 0
  export GIT_NO_REPLACE_OBJECTS=1
  TAG_OID=$(g rev-parse -q --verify "refs/tags/$VER") || fail "no tag $VER (qargi release finish $VER makes it)"
  [ -n "$(g cat-file -t "$TAG_OID" 2>/dev/null)" ] || fail "the tag $VER ($TAG_OID) $(no_commit_why g "$TAG_OID"). Nothing was changed"
  [ "$(g cat-file -t "$TAG_OID" 2>/dev/null)" = tag ] || fail "the tag $VER is $TAG_OID, a $(g cat-file -t "$TAG_OID" 2>/dev/null), not an annotated tag object: with release.tag_sign the tag of a release is the owner's signed tag object (qargi release sign-tag). Nothing was changed"
  nm=$(g rev-parse -q --verify "$TAG_OID^{commit}" 2>/dev/null) || fail "the tag $VER ($TAG_OID) $(no_commit_why g "$TAG_OID"). Nothing was changed"
  f=$DA_STATE/release/$PROJ-$VER.owner.json
  rt=$(jq -r '.tag.object // empty' "$f" 2>/dev/null) || rt=''
  if [ -n "$rt" ] && [ "$rt" != "$TAG_OID" ]; then
    # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
    REFUSE_MORE="the tag $VER here is the object $TAG_OID, and the owner receipt of $VER ($f) records the signed object $rt: it is not the release's tag, so release $1 does not use it. Nothing was changed. Look at it (git -C $(printf '%q' "$REPO") show $VER)"
    refuse tag-foreign verb="release $1" tag="$VER"
  fi
  ts_verify "$TAG_OID" || fail "the tag $VER ($TAG_OID) does not verify as the owner's signed tag of $VER on ${nm:0:12} (release.tag_sign): $TS_VWHY. Nothing was changed"
  TAG_RCPT=$TS_RCPT
}
# ts_publish_receipt -> the owner receipt of the release gets the verification publish made of the tag (receipts.publish, with the publication repository)
ts_publish_receipt() {
  local f=$DA_STATE/release/$PROJ-$VER.owner.json cur='{}'
  mkdir -p "$DA_STATE/release"
  [ ! -f "$f" ] || cur=$(cat "$f")
  jq -c --arg p "$PROJ" --arg v "$VER" --arg o "$TAG_OID" --arg c "$tc" --arg r "$(repo_slug)" --argjson rc "$TAG_RCPT" \
    '{schema: "qargi.release-owner-receipt/1", project: $p, version: $v} + . + {tag: (.tag // {name: $v, object: $o, target: $c}), receipts: ((.receipts // {}) + {publish: ($rc + {publication_repository: $r})})}' <<<"$cur" > "$f.tmp" \
    && mv -f "$f.tmp" "$f" || echo "qargi: warning: could not add the publish receipt to the owner receipt $f" >&2
}
ts_state_words() { case $1 in prepared) echo "prepared and awaits the owner's signature";; signed) echo "signed and not pushed";; push-attempted) echo "past an attempted push whose outcome is not known";; completed) echo "pushed, with its local steps left";; *) echo "$1";; esac; }
# pub_tag -> PT_STATE and PT_OID: the object id the tag VERSION names at the publication repository (repo.url, through gh api; the release is created
# there): found (PT_OID), absent, or unchecked (PT_WHY)
pub_tag() {
  local out rc=0
  PT_STATE=unchecked PT_OID='' PT_WHY=''
  command -v "$GH" >/dev/null 2>&1 || { PT_WHY="gh is not installed"; return 0; }
  out=$(ghq api "repos/$(repo_slug)/git/ref/tags/$VER" --jq '.object.sha' 2>&1 </dev/null) || rc=$?
  if [ "$rc" = 0 ] && printf '%s' "$out" | grep -qxE '[0-9a-f]{40}|[0-9a-f]{64}'; then PT_STATE=found PT_OID=$out
  elif grep -qi 'not found\|HTTP 404' <<<"$out"; then PT_STATE=absent
  else PT_WHY=$(printf '%s' "$out" | grep -v '^[[:space:]]*$' | head -1 | cut -c1-120); fi
}
# The tag lines of the cut plan, the finish plan and status are shown only: they stay out of every plan token (the finish token covers release.tag_sign itself) and
# no refusal reads them. ts_host -> TS_HOST, whether an owner key is in use on this host for a tag that is still to be signed (lib/release_sign.py signing-state,
# which reads the owner signers file once), and TS_KEY: yes, no, or empty when that is not known. TS_NOOWNER is set when owner.principal or owner.application is
# missing: sign-tag then refuses whatever the signers file lists, so TS_HOST says that and the line does not say that the tag will be signed
TS_NOOWNER=''
ts_host() {
  local doc code who=$TS_PRINCIPAL how="release sign-tag --key or --signature"
  ! sign_on_host_off || how="release sign-tag --signature"
  TS_NOOWNER=''; [ -n "$TS_PRINCIPAL" ] && [ -n "$TS_APP" ] || TS_NOOWNER=1
  doc=$(python3 -I "$RS" signing-state --af "$af" --repo "$REPO" 2>/dev/null </dev/null) || doc=''
  [ "$(jq -r 'has("principal") and .principal == null' <<<"$doc" 2>/dev/null)" != true ] || TS_NOOWNER=1
  if [ -n "$TS_NOOWNER" ]; then
    TS_KEY=no TS_HOST="the owner answers are incomplete (owner.principal and owner.application are both needed): release sign-tag refuses until they are set (qargi project validate $PROJ names what is missing)"
    return 0
  fi
  doc=$(jq -r '[(if .keys == null then "" elif .keys > 0 then "yes" else "no" end), .code // "",
                (.why | sub("^the owner signers file"; "this host\u0027s owner signers file")) + (if .unprotected == true then " (the file is unprotected: this user can rewrite it)" else "" end)]
               | map(gsub("[^ -~]"; "?")) | join("\u001f")' <<<"$doc" 2>/dev/null) || doc=''
  IFS=$'\x1f' read -r TS_KEY code TS_HOST <<<"$doc"
  case $TS_KEY in
    yes) ;;
    no) TS_HOST="no key in use on this host ([$code] $TS_HOST): $how and the push of finish refuse here until its owner signers file lists an accepted key for git for $who (qargi owner signers status --project $PROJ); sign-tag --request still writes a request";;
    *) TS_HOST="whether an owner key is in use on this host is not checked (${TS_HOST:-the helper gave no answer})";;
  esac
}
# ts_unsigned -> the tag line of a finish with release.tag_sign off
ts_unsigned() { echo "tag: unsigned: release.tag_sign is not true for $PROJ, so finish makes an annotated tag with no signature"; }
# The words of a state are those of the plan of qargi upgrade (sig_state in lib/upgrade.sh).
# ts_tag_state OID -> TS_ST, what the signature of the existing tag object OID (the id refs/tags/VERSION holds, never a peeled one) is on this host: signed, unsigned,
# no-key, not-verified or not-checked (lib/release_sign.py tag-state); TS_STCODE its code, TS_STWHY the reason and TS_SAYS the words for status. Uses nm, the tag's commit
ts_tag_state() {
  local doc
  if [ -z "$nm" ]; then
    TS_ST=not-checked TS_STCODE=object-read TS_SAYS=$(GIT_NO_REPLACE_OBJECTS=1 no_commit_why g "$1"); TS_STWHY="it $TS_SAYS"
    [ "$TS_SAYS" != "points at no commit" ] || TS_STCODE=usage TS_SAYS="is not checked: it points at no commit"
    return 0
  fi
  doc=$(python3 -I "$RS" tag-state --af "$af" --repo "$REPO" --git-dir "$(ts_gitdir)" --oid "$1" --tag "$VER" --target "$nm" 2>/dev/null </dev/null) || doc=''
  doc=$(jq -r '(.receipt // {}) as $r | [.state, .code // "", .why,
      (if .state == "signed" then "is signed by \($r.principal) (\($r.key_type) \($r.key_fingerprint)"
           + (if .principal_from == "line" then "; the principal is the one of line \($r.line) of \(.signers_path), which lists the key for git: the project has no owner.principal and owner.application" else "" end)
           + (if .application_checked == false then "; application \($r.application), not compared" else "" end)
           + (if .unprotected == true then "; \(.signers_path) is unprotected: this user can rewrite it" else "" end) + ")"
       elif .state == "unsigned" then "is unsigned: \(.why)"
       elif .state == "no-key" then "cannot be checked here: no key in use on this host ([\(.code)] \(.why))"
       elif .state == "not-verified" then "does not verify: [\(.code)] \(.why)"
       else "is not checked: [\(.code)] \(.why)" end)]
      | map(gsub("[^ -~]"; "?")) | join("\u001f")' <<<"$doc" 2>/dev/null) || doc=''
  IFS=$'\x1f' read -r TS_ST TS_STCODE TS_STWHY TS_SAYS <<<"$doc"
  [ -n "$TS_ST" ] || { TS_ST=not-checked TS_STCODE=error TS_STWHY="the helper gave no answer" TS_SAYS="is not checked: the helper gave no answer"; }
}
# ts_status -> the lines of release status for release.tag_sign: the state of a finish that is on its way, else whether the tag verifies as the owner's. TS_HELD is
# set while the finish is on its way: status then leaves out what looks at a released tag. A tag that does not verify now because its key is not listed any more
# (sig-key) or its line's valid-before passed (sig-expired), and whose object the owner receipt of VERSION records, reads `verified at T by KEY, currently unlisted`
# from the latest verification of that receipt: display only, backed by this host's own receipt (never by a date in the tag); the verbs still refuse the tag.
# A tag that no key of this host can check reads `cannot be checked here`. With release.tag_sign off, an existing tag's own state comes first, then the setting
# ts_status_request -> the line of release status for the signature request of a prepared finish (TS_HELDREC): open (its payload's sha256, its expiry and its
# directory) or expired; nothing without a request
ts_status_request() {
  local r psha exp dir
  r=$(jq -r 'select((.request // {}).kind == "release-tag") | .request | [.payload_sha256, .expires, .dir] | map(. // "") | join("\u001f")' "$TS_HELDREC" 2>/dev/null) || r=''
  [ -n "$r" ] || return 0
  IFS=$'\x1f' read -r psha exp dir <<<"$r"
  if [[ "$(now)" < "$exp" ]]; then echo "tag_sign: prepared; a signature request is open (payload sha256 $psha, expires $exp): $dir. Next: qargi release sign-tag $VER$hot --signature FILE"
  else echo "tag_sign: prepared; the signature request expired at $exp (payload sha256 $psha), and a signature of it is not used: qargi release sign-tag $VER$hot --request writes a new one"; fi
}
ts_status() {
  local nm oid hot f past now_at was_at
  TS_VWHY=''
  ts_held
  hot=''; [ "$TS_HELDKIND" != hotfix ] || hot=' --hotfix'
  # An attempted push still needs observation at its recorded destination.
  if [ "$TS_HELD" = prepared ] || [ "$TS_HELD" = signed ]; then
    # Status can find a preparation even when the branch or origin is gone,
    # or the lookup was for the other kind of release. Only a local finish
    # can proceed without a pull request lookup.
    if [ "$TS_HELDKIND" != "$KIND" ] ||
       { [ "$PR_SCOPE" = local ] && ! jq -e --arg h "$h" '
           .pushed == false and .ctx.pr_scope == "local" and .ctx.head == $h
         ' "$TS_HELDREC" >/dev/null; }; then
      TS_PR_STATUS=unconfirmed
    fi
    # A branch that moved is a fact of its own, whatever the pull request shows: finish then gives the preparation up (ts_inputs, ts_stale_plan).
    # A branch or an origin that is missing, and the other kind of release, stay unconfirmed.
    now_at=$(sha_of "$BR") was_at=$(jq -r '.ctx.head // empty' "$TS_HELDREC" 2>/dev/null) || was_at=''
    if [ "$TS_HELDKIND" = "$KIND" ] && [ -n "$now_at" ] && [ -n "$was_at" ] && [ "$now_at" != "$was_at" ] &&
       [ "$(jq -r '.pushed' "$TS_HELDREC")" = "$(g remote get-url origin >/dev/null 2>&1 && echo true || echo false)" ]; then
      TS_PR_STATUS=moved
    fi
    case $TS_PR_STATUS in
      moved)
        echo "tag_sign: $TS_HELD. $BR moved after the preparation, from ${was_at:0:12} to ${now_at:0:12}, so what was prepared is not what would be released. Run qargi release finish $VER$hot to review the separate plan to abandon this preparation. It requires its own approval. Then push the branch if origin lacks its head, wait for the checks and prepare again."
        return 0;;
      replaced)
        echo "tag_sign: $TS_HELD. The pull request changed. Run qargi release finish $VER$hot to review the separate plan to abandon this preparation. It requires its own approval."
        return 0;;
      unconfirmed)
        echo "tag_sign: $TS_HELD. The preparation is kept. Resolve the pull request identity before continuing."
        return 0;;
    esac
  fi
  case $TS_HELD in
    prepared) echo "tag_sign: prepared: the finish of $VER awaits the owner's signature; the merges are held under refs/qargi/pending/$VER/ and nothing is tagged, moved or pushed. Next: $(if sign_on_host_off; then echo "the owner signs a request on their signing machine ($(ts_sign_cmd "$hot"))"; else echo "the owner runs qargi release sign-tag $VER$hot --key FILE, or signs a request on their signing machine (qargi release sign-tag $VER$hot --request, then --signature FILE)"; fi)"
              ts_status_request; return 0;;
    signed)
      if [ "$PR_SCOPE" = local ]; then
        echo "tag_sign: signed locally. Next: qargi release finish $VER$hot to review the local moves."
      else
        echo "tag_sign: signed, not pushed: the owner's tag object $(jq -r '.refs[2].new // empty' "$TS_HELDREC" 2>/dev/null) of $VER is made here; master, the second target and the tag have not reached origin. Next: qargi release finish $VER$hot (the plan of the push)"
      fi
      return 0;;
    push-attempted) echo "tag_sign: push attempted: the atomic push of $VER was sent and its outcome is not known here; master and the second target have not moved here. Next: qargi release finish $VER$hot asks the push address first"; return 0;;
    completed) echo "tag_sign: pushed: origin holds the owner-signed tag of $VER; the local steps of finish are left. Next: qargi release finish $VER$hot"; return 0;;
  esac
  oid=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse -q --verify "refs/tags/$VER" 2>/dev/null) || { f=$(tag_lack); [ -z "$f" ] || echo "warning: tag_sign: $f"; return 0; }
  nm=$(GIT_NO_REPLACE_OBJECTS=1 g rev-parse -q --verify "$oid^{commit}" 2>/dev/null) || nm=''   # what git says is in the line below (no_commit_why)
  if [ -z "$TS_ON" ]; then
    ts_tag_state "$oid"
    echo "tag_sign: the tag $VER (${oid:0:12}) $TS_SAYS (release.tag_sign is not true for $PROJ$([ "$TS_ST" != signed ] || echo " now"))"
    return 0
  fi
  if [ -n "$nm" ] && [ "$(GIT_NO_REPLACE_OBJECTS=1 g cat-file -t "$oid")" = tag ] && ts_verify "$oid"; then
    echo "tag_sign: the tag $VER ($oid) verifies by its id as the owner's signed tag ($(ts_rcpt .principal), $(ts_rcpt .key_type) $(ts_rcpt .key_fingerprint))"
    return 0
  fi
  f=$DA_STATE/release/$PROJ-$VER.owner.json past=''
  case $TS_VWHY in
    *"[sig-key]"*|*"[sig-expired]"*)
      past=$(jq -r --arg o "$oid" 'select(.tag.object == $o) | [(.receipts // {})[] | objects | select((.verified_at | type) == "string" and (.key_fingerprint | type) == "string")]
              | sort_by(.verified_at) | last // empty | "\(.verified_at) by \(.key_type // "a key") \(.key_fingerprint)"' "$f" 2>/dev/null) || past='';;
  esac
  if [ -n "$past" ]; then
    echo "tag_sign: the tag $VER ($oid) was verified at $past, currently unlisted (the owner receipt $f; now: $TS_VWHY); assets, sign, site and publish refuse it"
  else
    if [ -n "$TS_VWHY" ]; then   # an annotated tag that did not verify: is there a key here to check it with, and is there a signature at all
      ts_tag_state "$oid"
      case $TS_ST:$TS_VWHY in
        no-key:*) echo "warning: tag_sign: the tag $VER ($oid) $TS_SAYS; assets, sign, site and publish refuse it"; return 0;;
        unsigned:*"[signers-"*|not-verified:*"[signers-"*) TS_VWHY="[$TS_STCODE] $TS_STWHY";;
        *"[signers-"*) past="[${TS_VWHY#*\[}"   # the helper gave no state: the refusal of the signers file says it alone
          echo "warning: tag_sign: the tag $VER ($oid) cannot be checked here: no key in use on this host (${past/]: /] }); assets, sign, site and publish refuse it"; return 0;;
      esac
    fi
    if [ -z "$nm" ]; then
      ts_tag_state "$oid"
      [ "$TS_STCODE" = usage ] || { echo "warning: tag_sign: the tag $VER ($oid) $TS_SAYS; assets, sign, site and publish refuse it"; return 0; }
    fi
    echo "warning: tag_sign: the tag $VER ($oid) is not the owner's signed tag: ${TS_VWHY:-$([ -n "$nm" ] && echo "it is not an annotated tag object" || echo "$TS_STWHY")}; assets, sign, site and publish refuse it"
  fi
}

case $verb in
  plan)
    rel_valid
    if [ -f "$CUTREC" ]; then
      if [ -n "$AGAIN" ]; then rm -f "$CUTREC" "$CUTREC.lock" "$CUTREC.tmp"; echo "note: the earlier cut record of $VER is discarded (--again)"
      else echo "a cut of $VER of $PROJ is recorded already; qargi release plan $VER${HOTFIX:+ --hotfix} --again discards it and plans anew:"; cut_report; exit 0; fi
    fi
    branch_exists "$BR" && die "$BR exists already: the cut begins with its start step; for a release that has begun use the single verbs (qargi release status $VER${HOTFIX:+ --hotfix})"
    branch_exists "$BASE" || die "no $BASE branch to start from"
    g rev-parse -q --verify "refs/tags/$VER" >/dev/null && die "the tag $VER exists already"
    [ -n "$DATE" ] || DATE=$(date +%F)
    printf '%s' "$DATE" | grep -Eq '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' || usage_die "--date YYYY-MM-DD"
    # the start step is planned by the verb itself, so its refusals (a develop that did not pass verify, an empty changelog) come before a token does
    sargs=(start "$VER" --project "$PROJ" --date "$DATE"); [ -z "$HOTFIX" ] || sargs+=(--hotfix); [ -z "$ALLOW_EMPTY" ] || sargs+=(--allow-empty-notes)
    src=0; sout=$(bash "$0" "${sargs[@]}" 2>&1 </dev/null) || src=$?
    if [ "$src" != 0 ]; then printf '%s\n' "$sout" >&2; exit "$src"; fi
    # the token of the start step is its last line when that whole line is the token line (lib/jsonplan.py token_line; release start writes
    # no structured result), never a line found anywhere in its output, which holds what other programs printed (a git filter, a man page step)
    stok=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import jsonplan; print(jsonplan.token_line(sys.stdin.read()) or "")' \
      "$(dirname "$(readlink -f "$0")")" <<<"$sout") || stok=''
    [ -n "$stok" ] || die "the plan of the start step does not end with its token line: $sout"
    b0=$(sha_of "$BASE"); msha=$(sha_of master)
    second=develop
    if [ "$KIND" = hotfix ]; then rels=$(open_release); [ "$(printf '%s' "$rels" | grep -c . || true)" != 1 ] || second=$rels; fi
    haspush=''; g remote get-url origin >/dev/null 2>&1 && haspush=1
    site=''; site_answers 2>/dev/null && [ "$SITE_ON" = true ] && site=1
    steps="start${haspush:+ push} finish${site:+ site}"
    fixp=$(fix_paths_derive); fixd=$(fragments_dir); fixl=$(printf '%s' "$fixp" | paste -sd' ' -)
    # a cut with a site step also covers whether the site branch is pushed, which branch it is and where origin is (site_dest): the same lines are in the record, and finish and site compare them again
    tokv=("$PROJ" "$KIND" "$VER" "$DATE" "$KEEP" "$ALLOW_EMPTY" "$BR" "$BASE" "$b0" "$msha" "$second" "$steps" "$stok" "$fixl")
    tokl="project:name kind:label version:name date:label keep:label allow-empty:label branch:ref base:ref head:sha master:sha second:ref steps:label start-plan:sha fix-paths:path"
    # a cut that pushes covers the push addresses of origin too (push_dest): push and finish compare them again, right before their pushes too
    pushdest='' pushfp='' pushshow=''
    if [ -n "$haspush" ]; then
      site_dest; pushdest=$SD_DEST pushfp=$SD_FP pushshow=$SD_SHOW
      pr_target
      tokv+=("$SD_LINE" "$PR_TARGET"); tokl+=" push-dest:name pull-request:name"
    fi
    sitebr='' sitedest='' sitefp='' siteshow=''
    if [ -n "$site" ]; then
      site_dest; sitebr=$SITE_BR sitedest=$SD_DEST sitefp=$SD_FP siteshow=$SD_SHOW
      tokv+=("$SD_PUSH" "$sitebr" "$SD_LINE"); tokl+=" site-push:label site-branch:ref site-dest:name"
    fi
    tok=$(printf '%s\n' "${tokv[@]}" | plan_token --basis "$tokl" --verb "release plan" --target "$PROJ:$VER")
    echo "cut $KIND $VER of $PROJ: one plan and one approval for the whole ceremony. Approve it once; then run each step with --plan $tok alone (the words are recorded once), and each step is refused, before anything moves, if what this plan fixed no longer holds."
    echo "1. start: create $BR from $BASE and bump the version (nothing is pushed). Its own plan:"
    python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import jsonplan; print(jsonplan.plan_text(sys.stdin.read(), sys.argv[2]))' \
      "$(dirname "$(readlink -f "$0")")" "$stok" <<<"$sout" | sed 's/^/     /'
    n=2
    if [ -n "$haspush" ] && [[ $PR_REPO == unsupported-* ]]; then
      echo "$n. push: push $BR to origin (a branch that shares no history with master is joined first). The repository is not on GitHub.com, so qargi opens and checks no pull request, and this approval does not cover the push: it takes its own plan and approval (qargi release push $VER${HOTFIX:+ --hotfix}). Then open the pull request into master yourself. The cut goes on from there: qargi release finish $VER${HOTFIX:+ --hotfix} --ignore-checks \"WORDS\" --plan TOKEN, with the cut's token and your own words on the review and the checks, which qargi cannot read, so finish also needs a passing whole-suite run at the head that is released (qargi release verify $VER${HOTFIX:+ --hotfix})"
      echo "   pull request target: $PR_TARGET (the push records the head for finish)"
      echo "   the push and finish steps push to origin at $pushshow (its push addresses, exactly: the approval records them, and a step is refused if a push to origin goes elsewhere when it runs)"
    elif [ -n "$haspush" ]; then
      echo "$n. push: push $BR to origin and open the pull request into master, so CI runs on the commit that will be released (a branch that shares no history with master is joined first). The cut covers the branch as start leaves it, and a fix that changes only these paths goes on under this approval: $fixl (docs/ and the manual pages are outside: a manual page is generated from the code). A commit that changes any other path is pushed with the push's own plan (release fix VER --push), shown and approved on its own, and the cut goes on from there. qargi release fix $VER --record journals the commits and says which of the two applies."
      echo "   pull request target: $PR_TARGET (the push records the open pull request number and head for finish). A branch-only push needs its own approval."
      echo "   the push and finish steps push to origin at $pushshow (its push addresses, exactly: the approval records them, and a step is refused if a push to origin goes elsewhere when it runs)"
    else echo "$n. push: not in this cut: the repository has no origin remote, so no CI runs; finish then needs a passing local whole-suite run at the head (qargi release verify $VER${HOTFIX:+ --hotfix})"; fi
    n=3
    echo "$n. finish: merge $BR into master with --no-ff (master is at ${msha:0:7}), tag $VER on that merge commit, merge the tag commit into $second with --no-ff$([ -n "$KEEP" ] && echo ", keep $BR" || echo ", delete $BR")$([ -n "$haspush" ] && echo ", then push master, $second and the tag together (all or none). THIS IS THE PUSH AND TAG GATE" || echo ". Nothing is pushed: the repository has no origin. THIS IS THE TAG GATE"): the approval words you give record that you released it.$([ -z "$TS_ON" ] || echo " release.tag_sign: the cut's approval covers finish up to its preparation (the merges held under refs/qargi/pending/$VER/, nothing moved, exit 4); the owner then signs the tag $(if sign_on_host_off; then echo "on their signing machine ($(ts_sign_cmd "${HOTFIX:+ --hotfix}"))"; else echo "($(ts_sign_cmd "${HOTFIX:+ --hotfix}"))"; fi), and the push of the signed tag takes the plan finish shows then, its own token and the owner's words, which this approval does not cover.") $([ -n "$haspush" ] && echo "Needs the pull request's checks passed (checks that were read and did not pass are refused, whatever words are given; checks that cannot be read can be passed over with --ignore-checks \"...\" at the call, in your own words, recorded, and a passing qargi release verify $VER${HOTFIX:+ --hotfix} at the head) and the branch still at the head that was pushed." || echo "Needs a passing local whole-suite run at the head of $BR (qargi release verify $VER${HOTFIX:+ --hotfix}) and the branch still at that head.")$(! has_answer finish_check || echo " release.finish_check runs in a copy of the branch first, before anything is merged, tagged or pushed (a non-zero exit refuses): $(answer_text finish_check).")"
    echo "   merge into: master, then the tag into $second; push: $([ -n "$haspush" ] && echo "yes, to origin/master, origin/$second and the tag $VER" || echo "no, master and $second stay local (no origin)")"
    if [ -z "$TS_ON" ]; then echo "   $(ts_unsigned)"
    else
      ts_host
      if [ -n "$TS_NOOWNER" ]; then echo "   tag: release.tag_sign is true, but $TS_HOST"
      else echo "   tag: signed by the owner (release.tag_sign, principal $TS_PRINCIPAL)$([ "$TS_KEY" = no ] && echo ", but " || echo "; ")$TS_HOST"; fi
    fi
    if [ -n "$site" ]; then
      if [ -n "$haspush" ]; then
        echo "4. site: build the documentation site of the tag $VER and commit it on $SITE_BR, then push $SITE_BR to origin as it stands then, including any local commits on it that origin does not have (a plain push, no force). finish does this step itself, right after its own push (which is final) and under this same approval; the approval records that it covers the push of $SITE_BR to origin at $siteshow (site_push, the branch and the push addresses, exactly): if the branch or origin changes, or origin is added or removed, the cut no longer covers the step and is planned again. If the build or the push of the site fails, the release stands, finish exits non-zero, and the step is run again with: qargi release site $VER --plan $tok"
      else
        echo "4. site: build the documentation site of the tag $VER and commit it on $SITE_BR (the repository has no origin, so this cut does not cover pushing it: finish does not run this step, it ends with 'next: qargi release site $VER', which has its own plan and token)"
      fi
      site_later
      [ -z "$SL_CUR" ] || echo "   a later release, $SL_CUR, is on the site branch already ($SITE_CONF on $SL_AT records it): the site of $VER would replace it, so the cut does not cover the site step while it is there: finish does not run it and ends with 'next: qargi release site $VER', which takes its own plan and approval (that plan says it replaces the site of $SL_CUR)"
    fi
    echo "publish is not in this cut: it creates the GitHub release of tag $VER with the changelog section as notes (and the release files, whose hashes exist only after the tag), and has its own plan after finish (qargi release publish $VER); skip it when the tag's release workflow publishes the release"
    echo "recorded in $CUTREC: the approval words, and each step as it runs; qargi release plan $VER${HOTFIX:+ --hotfix} (and release status) shows where the cut is, and a step can be run again after a refusal"
    if [ -z "$APPROVED" ]; then
      echo "plan token: $tok   (approve the whole cut once with: qargi release plan $VER${HOTFIX:+ --hotfix} --date $DATE${KEEP:+ --keep}${ALLOW_EMPTY:+ --allow-empty-notes} --plan $tok --approved \"...\")"
      exit 0
    fi
    cut_lead_only "approving the cut of a release"
    need_plan "$tok"
    # the approval is bound to the lead that records it (cut_lead_id; defence in depth only, see there): every step under the cut must be run by the same lead
    cut_lead_id ensure || {
      REFUSE_MORE=$LEAD_WHY
      if [ "$LEAD_CODE" = marshal-instance-moved ]; then refuse marshal-instance-moved; fi
      if [ "$LEAD_CODE" = marshal-instance-invalid ]; then refuse marshal-instance-invalid; fi
      REFUSE_MORE=''
      die "the lead identity cannot be determined ($LEAD_WHY), so the cut of $VER cannot be bound to the lead that approves it: nothing was recorded"
    }
    mkdir -p "$DA_STATE/release"
    jq -n --arg p "$PROJ" --arg v "$VER" --arg k "$KIND" --arg tok "$tok" --arg at "$(now)" --arg date "$DATE" --arg keep "$KEEP" --arg ae "$ALLOW_EMPTY" --arg b0 "$b0" --arg m "$msha" \
      --arg second "$second" --arg st "$stok" --arg words "$APPROVED" --argjson steps "$(printf '%s\n' "${steps// /$'\n'}" | jq -R . | jq -sc .)" --arg lead "$LEAD_ID" --arg pr "${PR_TARGET:-}" \
      --argjson sp "$([ -n "$site" ] && [ -n "$haspush" ] && echo true || echo false)" --arg sbr "$sitebr" --argjson sdest "${sitedest:-null}" --argjson pdest "${pushdest:-null}" --arg sfp "$sitefp" --arg pfp "$pushfp" --argjson fixpaths "$(printf '%s\n' "$fixp" | jq -R . | jq -sc .)" --argjson fixdirs "$(printf '%s\n' "$fixd" | jq -R 'select(. != "")' | jq -sc .)" \
      '{schema:1, project:$p, version:$v, kind:$k, token:$tok, at:$at, date:$date, keep:$keep, allow_empty:$ae, base_sha:$b0, master_sha:$m, second:$second, start_token:$st, steps:$steps, fix_paths:$fixpaths, fix_dirs:$fixdirs, approval:{words:$words, at:$at}, lead:{id:$lead}, pr_target:$pr, site_push:$sp, site_branch:$sbr, site_dest:$sdest, site_dest_fp:(if $sfp == "" then null else $sfp end), push_dest:$pdest, push_dest_fp:(if $pfp == "" then null else $pfp end), done:{}}' > "$CUTREC.tmp" \
      && chmod 600 "$CUTREC.tmp" && mv "$CUTREC.tmp" "$CUTREC" || die "could not write the cut record $CUTREC"
    audit_log "release:cut" "$PROJ $VER $KIND plan $tok steps: $steps"
    echo "approved the cut $tok of $KIND $VER in the words: $APPROVED"
    cut_next;;
  start)
    rel_valid
    branch_exists "$BR" && die "$BR exists already"
    branch_exists "$BASE" || die "no $BASE branch to start from"
    g rev-parse -q --verify "refs/tags/$VER" >/dev/null && die "the tag $VER exists already"
    if [ "$KIND" = release ]; then
      v=$(local_pass "$BASE"); rn=$(remote_pass_note "$BASE" "$(sha_of develop)")
      [ "$v" = "$(sha_of develop) pass" ] || die "${rn:-the whole suite has no passing run at the head of develop (qargi release verify $VER); run it at the checkpoint}, then start"
    fi
    date_given=$DATE; [ -n "$DATE" ] || DATE=$(date +%F)
    printf '%s' "$DATE" | grep -Eq '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' || usage_die "--date YYYY-MM-DD"
    b0=$(sha_of "$BASE")
    bump_worktree "$BASE"
    git -C "$WT" checkout -q --detach "$b0"
    # the preflight: every file the release must update is checked and rewritten in the temporary worktree first; a refusal
    # exits before any branch exists, so nothing has changed. A hotfix is cut from master, which does not have the content the hotfix brings (the
    # fix, its changelog entry, what a project's own check looks for), so release.preflight cannot pass there: it runs in a copy of the branch at `push`,
    # where it already runs, once the fix is committed (the plan says so)
    pre_line=''
    pk=$(preflight_key)
    if [ -n "$pk" ]; then
      if [ "$KIND" = hotfix ]; then pre_line="preflight (release.$pk): not run now: $BASE does not have the content this hotfix brings. It runs in a copy of $BR when you push, before anything is pushed (a non-zero exit refuses the push): $(answer_text "$pk")"
      else run_preflight "$WT"; pre_line="preflight (release.preflight): passed on $BASE (at ${b0:0:7}); it runs again in a copy of $BR when you push"; fi
    fi
    oldver=''; cl_line=''
    fragn=$(fragments_at "$b0" | grep -c . || true)   # with the answer release.changelog.fragments the fragments at the base count as notes: no --allow-empty-notes, and the branch folds them
    if [ "$VFILE" != none ]; then
      if [ -f "$WT/$VFILE" ]; then oldver=$(tr -d '[:space:]' < "$WT/$VFILE"); echo "$VER" > "$WT/$VFILE"; git -C "$WT" add -- "$VFILE"
      elif [ "$VFILE_SET" = true ]; then die "release.version_file: $VFILE is not a file at the head of $BASE (set it to none when the project has no version file)"; fi
    fi
    while IFS= read -r mp; do
      [ -n "$mp" ] || continue
      [ -f "$WT/$mp" ] || die "release.man_pages: $mp is not a file at the head of $BASE"
      python3 -I "$RL" manpage "$WT/$mp" "$mp" "$VER" "$DATE" "$oldver" || exit 1
      git -C "$WT" add "$mp"
    done < <(man_pages_at "$b0")
    if [ -f "$WT/CHANGELOG.md" ]; then
      cl_allow=$ALLOW_EMPTY; [ "$fragn" = 0 ] || cl_allow=1   # a fragment is a note: the unreleased section may be empty
      cl_rc=0; cl_out=$(python3 -I "$RL" changelog "$WT/CHANGELOG.md" "$VER" "$DATE" "$cl_allow" "$af" "$KIND") || cl_rc=$?
      if [ "$cl_rc" = 3 ]; then
        REFUSE_MORE=${cl_out#*$'\t'}
        refuse release-notes-empty verb="release $verb"
      fi
      [ "$cl_rc" = 0 ] || exit 1
      [ "$cl_out" != heading-added ] || cl_line="CHANGELOG.md: $BASE has no unreleased heading, so the heading for $VER was added with no entries; the changes of this hotfix are recorded under it on $BR, and release finish refuses until there are entries under it (the push preflight, when the project sets one, is its own)"
      git -C "$WT" add CHANGELOG.md
    fi
    # the plan: the branch, where it is cut from, the bump commit and the files it changes (all made in the temporary worktree above, so a refusal comes
    # before a token does); the token covers them, the date and the head of the base
    bumped=$(git -C "$WT" diff --cached --ignore-submodules=none --name-only)
    tok=$({ printf '%s\n%s\n%s\n%s\n%s\n%s\n%s\n' "$PROJ" "$KIND" "$BR" "$BASE" "$b0" "$VER" "$DATE"; printf '%s\n' "$bumped"; } | tee "$PSF" | plan_token --basis "project:name kind:label branch:ref base:ref head:sha version:name date:label files:path" --verb "release start" --target "$PROJ:$VER")
    echo "start $KIND $VER of $PROJ: create $BR from $BASE (at ${b0:0:7}), as one commit \"Bumped version number to $VER\" on top of it; nothing is pushed"
    bl='none (an empty commit)'; [ -z "$bumped" ] || bl=$(printf '%s' "$bumped" | paste -sd, - | sed 's/,/, /g')
    echo "files the commit changes: $bl"
    echo "the version becomes $VER${oldver:+ (was $oldver)} and the changelog (and a man page) is dated $DATE"
    [ -z "$cl_line" ] || echo "$cl_line"
    [ "$fragn" = 0 ] || echo "changelog fragments (release.changelog.fragments: $(fragments_dir)): $fragn fragment$([ "$fragn" = 1 ] || echo s), to be folded on the branch"
    [ -z "$pre_line" ] || echo "$pre_line"
    hn=$(hotfix_develop_note) && echo "warning: $hn"
    if [ -z "$APPROVED" ]; then
      dry_go
      echo "plan token: $tok   (apply with: qargi release start $VER${HOTFIX:+ --hotfix}${date_given:+ --date $date_given}${ALLOW_EMPTY:+ --allow-empty-notes} --plan $tok --approved \"...\")"
      [ -n "$DRY_RUN" ] || exit 0
    fi
    [ -z "$DRY_RUN" ] || dry_after_plan start "$tok" "project kind branch base head version date files"
    step_gate start "$tok"
    # the bookkeeping of an earlier finish of this version (the master merge commit it parked, the merges resolved but not applied) belongs to a
    # release that was given up: the branch is new, so none of it can be used any more. Only files; a merge still waiting in a worktree is the lead's to remove.
    rm -f -- "$DA_STATE/conflicts/$PROJ-$KIND-$VER-into-"*.master "$DA_STATE/conflicts/$PROJ-$KIND-$VER-into-"*.done
    wcommit --allow-empty -m "Bumped version number to $VER"
    g update-ref "refs/heads/$BR" "$(git -C "$WT" rev-parse HEAD)" "" || die "could not create $BR"
    audit_log "release:start" "$PROJ $BR"
    cut_done start "$(sha_of "$BR")"
    journal_ref "$REPO" "refs/heads/$BR" "" "$(sha_of "$BR")" "$KIND:start"
    echo "created $BR from $BASE ($(g rev-parse --short "$BR")): the version is $VER and the changelog (and a man page) is dated $DATE"
    if [ "$KIND" = release ]; then   # what the release contains: the features merged into develop since the previous tag (--no-ff merges "Merge branch 'feature/...'")
      prev=$(g describe --tags --abbrev=0 --match '[0-9]*' "$b0" 2>/dev/null || true)
      feats=$(g log --first-parent --merges --format='%h %s' "${prev:+$prev..}$b0" | sed -n "s/^\([0-9a-f]*\) Merge branch '\(feature\/[^']*\)'.*/  \1 \2/p")
      if [ -n "$feats" ]; then echo "features merged into develop since ${prev:-the first commit} ($(printf '%s\n' "$feats" | wc -l)):"; printf '%s\n' "$feats"
      else echo "no feature was merged into develop since ${prev:-the first commit}"; fi
    fi
    if branch_exists master && no_merge_base master "$BR"; then echo "note: $(unrelated_note)"; fi
    if jq -e '(.release? // {}) | (.version_files // []) | length > 0' "$af" >/dev/null 2>&1; then version_files_report "$BR"
    else echo "other files that carry the version (a manifest) are yours to bump on this branch"; fi
    echo "only minor fixes belong here; new features wait for the next release. Then: qargi release push $VER${HOTFIX:+ --hotfix}"
    cut_next;;
  status)
    h=$(sha_of "$BR")
    if [ -z "$h" ]; then
      suite_verdict "$BASE"
      echo "no $BR yet. develop is at $(g rev-parse --short develop 2>/dev/null || echo '?'), full suite: ${SV_TEXT:-not run}"
      gates_line "$BASE"
      suite_env_status "$BASE" "qargi release verify $VER${HOTFIX:+ --hotfix}"
      [ -z "$SV_NOTE" ] || echo "$SV_NOTE"
      remote_report "$BASE"
      ts_status
      case $TS_HELD in prepared|signed|push-attempted) ;; *) tag_checks; sign_status;; esac
      site_status
      case $TS_HELD in prepared|signed|push-attempted) ;; *) post_release;; esac
      cut_report
      exit 0
    fi
    echo "$KIND $VER of $PROJ on $BR at $(g rev-parse --short "$BR"), $(g rev-list --count "$BASE..$BR") commit(s) ahead of $BASE"
    g log --format='  %h %s' "$BASE..$BR" | head -20
    if branch_exists master && no_merge_base master "$BR"; then echo "warning: $(unrelated_note)"; fi
    hn=$(hotfix_develop_note) && echo "warning: $hn"
    suite_verdict "$BR"
    echo "full suite: ${SV_TEXT:-not run on this branch}"
    gates_line "$BR"
    suite_env_status "$BR" "qargi release verify $VER${HOTFIX:+ --hotfix}"
    [ -z "$SV_NOTE" ] || echo "$SV_NOTE"
    version_files_report "$BR"
    remote_report "$BR"; remote_report "$BASE"
    g rev-parse -q --verify "refs/tags/$VER" >/dev/null && echo "tag $VER exists" || true
    if g remote get-url origin >/dev/null 2>&1; then pr_checks_print; fi
    ts_status   # release.tag_sign: prepared, signed and not pushed, push attempted; else whether the tag is the owner's
    case $TS_HELD in prepared|signed|push-attempted) ;; *) tag_checks; sign_status;; esac   # a tag not released yet has no release, signature or after-steps to look at
    site_status
    case $TS_HELD in prepared|signed|push-attempted) ;; *) post_release;; esac
    cut_report;;
  verify)
    rel_valid
    if [ -n "$GATES" ]; then gates_need "feature or release"; else [ -n "$TESTCMD" ] || die "no test_command (or release.test_command) in the answers for $PROJ: qargi project set $PROJ test_command '...'"; fi
    on=$BR; branch_exists "$BR" || on=$BASE
    h=$(sha_of "$on"); [ -n "$h" ] || die "no branch $on"
    if [ "$on" = "$BR" ] && branch_exists "$BASE"; then
      rel_task_gate "release verify" "$h"
      [ -z "$TC_NOSTART" ] || echo "warning: $BR: $TC_NOSTART"
    fi
    [ "$on" != "$BR" ] || rel_trailer_gate "release verify" "$h"   # under review.trailer_policy reject: no run is spent on a head that push and finish would refuse
    suite_env_prepare "qargi release verify $VER${HOTFIX:+ --hotfix}" "$on" "$h"   # the launcher's attempt and the waiver, before anything is made (verify.environment)
    busy_begin release-verify "$VER"   # from here to the end of the verb, the wait for the slot included: a second verify of this version sees it (busy_same_refuse)
    worktree "$h"
    # the CI jobs of the tree being verified against the gate names: a warning each, a refusal with --strict (before the gates run)
    ci_scan "$WT"
    [ -z "$STRICT" ] || [ "$CI_UNMATCHED" = 0 ] || die "--strict: $CI_UNMATCHED CI job(s) match no declared gate name ($([ -n "${GATES:-}" ] && echo 'named above' || echo 'no gate is declared')); nothing was run. Declare a gate of the job's name or id, or run it without --strict"
    other_runs_warning
    squeue_acquire "release verify" "$VER" "$h" "$QUEUE_WAIT" --command="$TESTCMD" --env-id="${SUITE_ENV_ID:-}"   # the slot of the queue, until the suite has ended and its log is read; at the --queue-wait bound the run is refused here, and nothing is spent
    suite_env_claim_now   # the waiver is used here, once nothing can refuse the run any more (a --strict or a --queue-wait refusal above spends nothing)
    echo "running the whole suite on $on at $(g rev-parse --short "$on"): $TESTCMD"
    squeue_expect_line
    [ -z "$SUITE_ENV" ] || echo "verify.environment: on (id $SUITE_ENV_ID): the suite starts through the launcher$([ -z "$ENV_WAIVE" ] || echo ", waiving $ENV_WAIVE")"
    gates_note
    t0=$SECONDS   # after the wait: the seconds of the record are the suite's
    history_prepare "release verify" "$VER" "$on" "$h"
    if run_suite_logged "release-$VER"; then res=pass; else res=fail; fi
    suite_env_settle
    history_end "$res"
    record_suite "$on" "$h" "$res" "$((SECONDS - t0))"
    echo "full suite: $res at $(g rev-parse --short "$on")$(suite_env_note "$on")"
    frep=''; [ "$res" = pass ] || frep=$(suite_failure_report)   # read now, printed below: the log is the next run's as soon as the slot is let go
    squeue_release   # after the readers of the log, the gate list and the reports of the launcher (named by the version: the next run of this name rewrites them once it has the slot), before the checks that ask GitHub
    busy_end
    if [ "$on" = "$BR" ]; then version_files_report "$BR"; fi
    tag_checks
    [ -z "$frep" ] || printf '%s\n' "$frep"
    [ "$res" = pass ];;
  fix)
    # a worktree on the release branch to commit a fix in, once the pull request's checks failed or review asked for a change
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR (qargi release start $VER${HOTFIX:+ --hotfix})"
    g rev-parse -q --verify "refs/tags/$VER" >/dev/null && die "the tag $VER exists already: $BR was finished, a fix is a hotfix now (qargi release start $VER --hotfix)"
    if [ -n "$FIXREC" ]; then fix_record; exit 0; fi
    fw=$(held "$BR")
    if [ -z "$fw" ]; then
      wtp=$WT_ROOT/$BR; [ ! -e "$wtp" ] || die "$wtp exists already but does not hold $BR: remove or move it"
      mkdir -p "$(dirname "$wtp")" && g worktree add -q "$wtp" "$BR" || die "could not make the worktree of $BR at $wtp"
      fw=$wtp; echo "created the worktree of $BR at $fw"
    else
      echo "$BR is checked out in $fw already"
    fi
    [ -z "$(git -C "$fw" status --porcelain 2>/dev/null)" ] || echo "note: $fw has uncommitted changes"
    echo "worktree: $fw"
    echo "next: fix there (minor fixes only) and commit on $BR; then qargi release fix $VER${HOTFIX:+ --hotfix} --record journals the commits (no plan, no approval) and says whether they stay inside the cut; push the fix with: qargi release fix $VER${HOTFIX:+ --hotfix} --push (the same as release push: a plan token and an approval; it updates the open pull request, whose checks run again)"
    echo "when the checks pass: qargi release finish $VER${HOTFIX:+ --hotfix} (finish removes the worktree)";;
  push)
    rel_valid
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR (qargi release start $VER${HOTFIX:+ --hotfix})"
    g remote get-url origin >/dev/null 2>&1 || die "the repository has no origin remote to push $BR to"
    ref_lock_check "refs/heads/$BR" "qargi release push $VER${HOTFIX:+ --hotfix}"   # a lock file a killed hold left: named before anything is planned
    join='' msha=''; if branch_exists master && no_merge_base master "$BR"; then join=1; msha=$(sha_of master); fi   # the plan joins the history of master first (the master it shows)
    push_draft_gate "$h"   # the head the plan pins carries no draft (.qargi-drafts/): refused before any plan, related histories or not
    rel_trailer_gate "release push" "$h"   # nor, under review.trailer_policy reject, a refused attribution line in a commit no long-lived branch holds
    site_dest; pdest=$SD_DEST pfp=$SD_FP   # the push addresses of origin: the token covers them (their fingerprint too), and they are read again right before the push
    echo "push: yes, to origin/$BR (no other branch is pushed; a plain push, never forced)"
    echo "push addresses: $SD_SHOW (the approval covers these; the push is refused if a push to origin goes elsewhere when it is made)"
    rel_trailer_plan "$h"   # with the attribution rule on, that no commit has a refused line; nothing with it off
    if [ -n "$join" ]; then
      echo "master (at $(g rev-parse --short master)) and $BR have no merge base: they share no history, so finish could not merge them (git refuses unrelated histories; master may be one snapshot commit)"
      echo "join the history of master: merge master into the release branch keeping the release tree (-s ours --allow-unrelated-histories), as a new commit on $BR before the push; the tree of $BR must be the same before and after (checked: the branch does not move otherwise), and master must still be at ${msha:0:7}; the lead's hooks and signing do not run on it"
      jb=$(join_blocker "$BR"); [ -z "$jb" ] || echo "warning: $jb"
    fi
    pk=$(preflight_key); [ -z "$pk" ] || echo "preflight (release.$pk, run in a copy of $BR before the push): $(answer_text "$pk")"
    push_since_cut
    fragments_check "$h"
    notes_report
    remote_report "$BR"
    pw=$(wt_of "$BR"); [ -z "$pw" ] || [ -z "$(git -C "$pw" status --porcelain 2>/dev/null)" ] || echo "warning: $pw has uncommitted changes: only what is committed on $BR is pushed"
    pr_before_push "$RTIP"
    planned_pr=$PR_PUSH old_num=$PR_NUM
    echo "pull request target: $PR_TARGET"
    case $PR_STATE in
      unchecked|nogh)
        echo "merge into: $PR_BASE (push $BR at ${h:0:12} to origin)"
        echo "warning: pull request lookup failed; this plan only pushes the branch and reports the unverified pull request as a failure";;
      unsupported) echo "merge into: $PR_BASE (open the pull request on your forge after pushing $BR at ${h:0:12})";;
      *)
        echo "merge into: master, by the pull request this push opens or updates (finish merges it later)"
        echo "push $BR (at $(g rev-parse --short "$BR")) to origin and open a pull request into master, so CI runs on the commit that will be released";;
    esac
    [ -z "$PR_NUM" ] || echo "the pull request #$PR_NUM of $BR is open already: the push updates it (at $RTIP)"
    # with the attribution rule on, the rule and its keys are one more line of the token (TRAILER_LINE): a rule switched off or changed after the plan is a stale plan
    tok=$( { printf '%s\n' "$PROJ" "$BR" "$h" "$SD_LINE" "$planned_pr"; [ -z "$TRAILER_ON" ] || printf '%s\n' "$TRAILER_LINE"; [ -z "$join" ] || printf 'join\n%s\n' "$msha"; } | tee "$PSF" | plan_token --basis "project:name branch:ref head:sha push-dest:name pull-request:name${TRAILER_ON:+ trailer-policy:name} join:label master:sha" --verb "release push" --target "$PROJ:$VER")
    if [ -z "$APPROVED" ]; then dry_go; echo "plan token: $tok   (apply with: qargi release push $VER${HOTFIX:+ --hotfix} --plan $tok --approved \"...\")"; [ -n "$DRY_RUN" ] || exit 0; fi
    [ -z "$DRY_RUN" ] || dry_after_plan push "$tok" "project branch head push-dest pull-request${TRAILER_ON:+ trailer-policy}${join:+ join master}"
    step_gate push "$tok"
    # the destination the approval covered, carried to the check right before the push: under the cut the one its record keeps (cut_push_why compared it at the
    # gate), else the one this plan's token covers; never another reading of origin
    [ -z "$CUT" ] || { pdest=$(jq -c '.push_dest' "$CUTREC"); pfp=$(cut_get '.push_dest_fp // empty'); }
    # the commits the lead made with git on the branch since the journal last had it are journaled first, so a run prepared before them verifies (what `release fix --record` does)
    journal_catchup local "refs/heads/$BR" "$h" "$KIND:fix" || echo "note: the journal does not lead to ${h:0:7} on $BR ($REACH_NONE): qargi local verify will refuse a run prepared while $BR was at another commit" >&2
    [ -z "$CUT" ] || [ -z "$CW_FIX" ] || cut_done fix "$h"   # inside the cut's paths: the fix is recorded, and the push under the cut records the head after it
    worktree "$h"; run_preflight "$WT"; cleanup
    if [ -n "$join" ]; then
      need_free_wt "$BR"
      join_history "$h" "$msha"; h=$JOINED
      echo "joined the history of master: $BR is at ${h:0:7} (a merge of master that keeps the tree)"
      audit_log "release:join" "$PROJ $BR"
    fi
    rb0=$RTIP; [ "$RSTATE" = found ] || [ "$RSTATE" = absent ] || rb0=$(remote_was "$BR")   # remote_report asked origin live
    if ! push_dest_held "$pdest" "$pfp" "$BR"; then   # what the token covered (push-dest) moved after the gate: the refusal of a plan that no longer holds
      REFUSE_MORE="$BR was not pushed$([ -z "$join" ] || echo " (it is at the join commit ${h:0:7} here)"): run qargi release push $VER${HOTFIX:+ --hotfix} again for a plan of the push to origin as it is now"
      refuse plan-stale moved=push-dest
    fi
    push_draft_gate "$h"   # again on the head that is pushed (the join commit when there is one), right before the push
    rel_trailer_gate "release push" "$h"
    # the secret scan of exactly what the push sends (gitflow.sh, push_secret_scan): from the tip origin has for the branch, asked live, else from origin's master
    # (the base of the pull request), else the whole history of the head; a scan that does not pass refuses (push-secret-scan) and nothing is pushed
    push_secret_scan "release push" "nothing was pushed: $BR here is at ${h:0:12}$([ -z "$join" ] || echo " (the join commit)"); take the secret out of $BR, then run qargi release push $VER${HOTFIX:+ --hotfix} again for a plan of the branch as it is" "$BR" "$h" master
    remote_tip "$BR"
    pr_before_push "$RTIP"
    [ "$planned_pr" = "$PR_PUSH" ] || pr_scope_refuse before-push "the pull request changed after the plan: nothing was pushed"
    # The scan and the forge lookup both ran since the first address check.
    push_dest_held "$pdest" "$pfp" "$BR" || refuse plan-stale moved=push-dest
    # the branch is pushed by its name with -u, as before (a pre-push hook sees its ref, and git sets the upstream), and held at the head the plan showed while git
    # pushes it (push_hold), so the push sends that head and the report is read against it (push_outcome)
    if ! push_hold "refs/heads/$BR" "$h"; then
      if [ -n "$PH_LOCK" ] && [ "$(sha_of "$BR")" = "$h" ]; then   # at the head the plan showed, and locked: a git process holds it, or a killed one left its lock file
        fail "$BR is at ${h:0:7}, the head the plan showed, and is locked by $(lock_q "$PH_LOCK"): a git command running in $REPO holds it, or one that was killed left it. Nothing was pushed, and the lock file is left as it is. $(ref_lock_step "$PH_LOCK"), and run this again"
      fi
      REFUSE_MORE="$BR is not at ${h:0:7}, the head the plan showed, or another git process holds it: nothing was pushed; run qargi release push $VER${HOTFIX:+ --hotfix} again for a plan of the branch as it is now"
      refuse plan-stale moved=head
    fi
    push_journal_url ${SD_RAW[@]+"${SD_RAW[@]}"}   # the repository a journal line of the push names, read with the push addresses right before it
    prc=0; pout=$(g push --porcelain --no-progress --no-follow-tags -u origin "$BR") || prc=$?
    push_unhold
    if [ "$prc" != 0 ]; then [ -z "$pout" ] || printf '%s\n' "$pout" >&2; die "pushing $BR failed"; fi
    # the journal line is the move the push reported, to the repository the line can name; a push that moved nothing (origin had the head) needs none
    push_outcome "$pout" "refs/heads/$BR" "$rb0" "$h"
    if [ "$PS_STATE" = updated ] && [ -n "$PJ_URL" ]; then journal_line "$REPO" "refs/heads/$BR" "$PS_OLD" "$PS_NEW" "$KIND:push" "$PJ_URL" ''
    elif [ "$PS_STATE" = updated ]; then echo "qargi: warning: the push of $BR is not journaled ($PJ_WHY): a run prepared before it will not verify and must be prepared again" >&2
    elif [ "$PS_STATE" != unchanged ]; then echo "qargi: warning: the push of $BR is not journaled ($PS_WHY): a run prepared before it will not verify and must be prepared again" >&2; fi
    [ "$PS_STATE" != updated ] || [ "$PS_NEW" != "$h" ] || cut_sent "$h"
    audit_log "release:push" "$PROJ $BR"
    pr_after_push "$old_num" "$RTIP"
    cut_done push "$h" "" "$([ -n "$CUT" ] || echo "$tok")"   # a push under its own plan records its token (own_plan) and re-anchors the cut: a later fix is counted from this head
    if [ "$PR_STATE" = unsupported ]; then echo "when the review and the checks on your forge are done: qargi release finish $VER${HOTFIX:+ --hotfix} --ignore-checks \"WORDS\" (your own words: qargi cannot read the checks there, so it also needs a passing whole-suite run at this head: qargi release verify $VER${HOTFIX:+ --hotfix})"
    else echo "when its checks pass: qargi release finish $VER${HOTFIX:+ --hotfix}"; fi
    cut_next;;
  finish)
    # a lock file of the tag (one a finish killed while it held the tag left, say) is named before anything is read or dropped: the drop of a stale record deletes the tag
    ref_lock_check "refs/tags/$VER" "qargi release finish $VER${HOTFIX:+ --hotfix}"
    # a finish that was cut off after its push left a record (gitflow.sh, intent_*): complete it, or drop it when the push never happened
    intent_lock "$KIND-$VER"
    # with release.tag_sign (or a record made under it) the owner-signed machine: prepared, signed, push-attempted, completed (ts_finish)
    if ts_is; then ts_finish; exit 0; fi
    if intent_has "$KIND-$VER"; then
      intent_probe "$KIND-$VER"
      if [ "$IP" = old ]; then
        # its tag and record are removed with the apply (after the plan token is checked), never by a plan alone; the tag is checked now to be the one it made
        STALE_REC=1; intent_drop "$KIND-$VER" --check
        if [ -z "$APPROVED" ]; then echo "note: an earlier finish of $VER stopped before anything reached origin or moved here; its tag and record are removed when this plan is applied" >&2; fi
      else
        [ "$IP" != new ] || finish_resume_dests "$KIND-$VER"   # intent_probe asked the fetch address: every push address must hold what the finish pushed
        release_finish_resume; exit 0
      fi
    fi
    h=$(sha_of "$BR"); [ -n "$h" ] || die "no branch $BR"
    branch_exists master && branch_exists develop || die "git-flow needs a master and a develop branch"
    [ -n "${STALE_REC:-}" ] || ! g rev-parse -q --verify "refs/tags/$VER" >/dev/null || die "the tag $VER exists already"   # a stale finish's own tag is dropped at the apply
    rel_valid
    ftmp=$(mktemp -d "$DA_STATE/.release-chk.XXXXXX")
    if [ "$VFILE" != none ]; then
      if [ -f "$REPO/$VFILE" ] || g cat-file -e "$BR:$VFILE" 2>/dev/null; then g show "$BR:$VFILE" 2>/dev/null | grep -qx "$VER" || { rm -rf "$ftmp"; die "$BR does not carry $VFILE $VER"; }; fi
    fi
    # a hotfix brings its own changelog entries (start may have added the heading empty): the section of the version must hold some, whatever the layout.
    # A normal release was checked at start; a branch with no CHANGELOG.md is not checked
    if [ "$KIND" = hotfix ] && g cat-file -e "$BR:CHANGELOG.md" 2>/dev/null; then
      g show "$BR:CHANGELOG.md" | tr -d '\r' > "$ftmp/changelog"   # a CRLF file: a blank line is not an entry
      rtmpl=$(jq -r '(.release? // {}).changelog.released // ""' "$af")
      if ! bash "$(dirname "$0")/changelog_section.sh" "$VER" "$ftmp/changelog" "$rtmpl" >/dev/null 2>&1; then
        rhead=$rtmpl; [ -n "$rhead" ] || rhead='## [{version}] - {date}'
        rhead=${rhead//\{version\}/$VER}; rhead=${rhead%%\{date\}*}; rhead=$(printf '%s' "$rhead" | sed -e 's/[[:space:]:,(–—-]*$//')
        rm -rf "$ftmp"; die "the CHANGELOG.md of $BR has no entries under '$rhead' (the section is missing or empty): a hotfix brings its own. Fix: record the entries under that heading on $BR (qargi release fix $VER --hotfix makes the worktree), commit, then finish. Nothing was changed"
      fi
    fi
    fragments_check "$h"   # with release.changelog.fragments: none may be left at the head, and the released section must have notes
    # the released section of the changelog: with no version file the changelog's heading is where the version is written; for a release the merges into master and develop
    # are held to it (finish_changelog), and a release branch whose CHANGELOG.md lacks it (the first commit of the branch, release start, dates it) would have nothing to
    # hold them to, so a merge that drops the file or the unreleased entries would pass. A hotfix with a version file was checked above; with the changelog fragments answer
    # fragments_check refused a missing section with its own code
    if { [ "$VFILE" = none ] || [ "$KIND" = release ]; } && g cat-file -e "$BR:CHANGELOG.md" 2>/dev/null; then
      g show "$BR:CHANGELOG.md" > "$ftmp/changelog"
      if [ "$VFILE" = none ]; then nosec="release.version_file is none and the CHANGELOG.md of $BR has no released section for $VER (release.changelog.released)"
      else nosec="the CHANGELOG.md of $BR has no released section for $VER (release.changelog.released; release start dates it in the first commit of the branch), so the changelog of the merges into master and develop cannot be held to it: nothing was changed. Restore the dated section with the notes of $VER on $BR (qargi release fix $VER makes the worktree), commit, push, then plan the finish again"; fi
      python3 -I "$RL" has-section "$ftmp/changelog" "$VER" "$af" || { rm -rf "$ftmp"; die "$nosec"; }
    fi
    # a manual page that leaves with an empty .TH date or version (a regenerated page that lost what `start` set) is not released
    emptyth=''
    while IFS= read -r mp; do
      [ -n "$mp" ] || continue
      g show "$BR:$mp" > "$ftmp/page" 2>/dev/null || continue
      python3 -I "$RL" th-empty "$ftmp/page" >/dev/null || emptyth+=" $mp"
    done < <(man_pages_at "$BR")
    rm -rf "$ftmp"
    [ -z "$emptyth" ] || die "the .TH line of$emptyth on $BR has no date or no version: set them (qargi release start sets both) before finishing"
    # the second target: develop, or for a hotfix the open release branch (the fix reaches develop when that is finished)
    second=develop
    if [ "$KIND" = hotfix ]; then
      rels=$(open_release); n=$(printf '%s' "$rels" | grep -c . || true)
      [ "$n" -le 1 ] || die "more than one release branch is open ($(echo "$rels" | tr '\n' ' ')): merge this hotfix into the right one by hand"
      [ "$n" = 0 ] || second=$rels
    fi
    detached_mix "$BR" master; detached_mix "$BR" "$second"
    if no_merge_base master "$BR"; then
      die "master and $BR share no history (no merge base; master may be one snapshot commit): git would refuse to merge them (unrelated histories) and nothing can be merged. Run qargi release push $VER${HOTFIX:+ --hotfix}: its plan joins the history of master into $BR (a merge that keeps the release tree), then wait for the checks of the pushed head and finish. Nothing was changed"
    fi
    if no_merge_base "$second" "$BR"; then
      if [ "$second" = develop ] && [ "$KIND" = hotfix ]; then   # no release is open: the second target is develop itself, and there is no release to finish first
        hn=$(hotfix_develop_note) || hn="develop and $BR share no history (no merge base) and no release is open, so finish could not merge $BR into develop (git refuses unrelated histories)"   # the note is empty when develop and master are related and only $BR is not
        die "$hn. Nothing was changed"
      fi
      die "$second and $BR share no history (no merge base): git would refuse to merge them (unrelated histories). Usually the first release is not finished yet, and its push joins the history of master (qargi release push VERSION): finish that release first, or join them by hand. Nothing was changed"
    fi
    rel_task_gate "release finish" "$h"
    draft_gate "$h" master "release finish" "$BR"   # a release or hotfix branch that carries a draft (.qargi-drafts/) is not merged
    rel_trailer_gate "release finish" "$h"   # nor, under review.trailer_policy reject, one with a refused attribution line in a commit no long-lived branch holds
    site_dest; pdest=$SD_DEST pfp=$SD_FP   # the push addresses of origin (none without one): the token covers them (their fingerprint too), and they are read again right before the push
    [ -z "$TS_ON" ] || ts_addr   # the push of an owner-signed release is atomic at one receiving repository: one push address (push-dest-multiple)
    rel_second_trailers "$(sha_of "$second")"   # nor does the push publish such a line of the open release branch that a hotfix goes into
    echo "merge into: master (tag $VER on the merge commit), then the tag into $second"
    task_check_notes
    rel_trailer_plan "$h"   # with the attribution rule on, that no commit has a refused line; nothing with it off
    if g remote get-url origin >/dev/null 2>&1; then echo "push: yes, to origin/master, origin/$second and the tag $VER (all or none)"; else echo "push: no, master and $second stay local (the repository has no origin)"; fi
    echo "finish $KIND $VER of $PROJ: merge $BR into master with --no-ff, tag $VER on it, merge tag $VER (the master merge commit) into $second with --no-ff${KEEP:+, keep $BR}$([ -n "$KEEP" ] || echo ", delete $BR")$(! g remote get-url origin >/dev/null 2>&1 || echo ", push master, $second and the tag together (all or none)")"
    [ -z "$pdest" ] || echo "push addresses: $SD_SHOW (the approval covers these; the push, and the deletion of origin/$BR, are refused if a push to origin goes elsewhere when they are made)"
    if [ -z "$TS_ON" ]; then ts_unsigned; else ts_host; fi
    [ -z "$TS_ON" ] || echo "tag: $(if [ -n "$TS_NOOWNER" ]; then echo "release.tag_sign is true, but $TS_HOST"; else echo "signed by the owner (release.tag_sign, principal $TS_PRINCIPAL, application $TS_APP)"; fi)$([ -n "$TS_NOOWNER" ] && echo ";" || echo ":") applying this plan builds the merges, holds them under refs/qargi/pending/$VER/ and stops (exit 4) before anything is tagged, moved or pushed; the owner signs the tag $(if sign_on_host_off; then echo "on their signing machine"; else echo "at their own terminal"; fi) ($(ts_sign_cmd "${HOTFIX:+ --hotfix}")), and finish then shows the plan of the push, which needs its own token and the owner's words: this token does not cover the push$([ -n "$TS_NOOWNER" ] || echo "; $TS_HOST")"
    # the commits the lead made with git on the branch (a fix, the entries of a hotfix), which the deletion takes into the journal (journal_reach): how
    # many, and from where to where. For origin's branch when it is at the head that is released, as the apply requires (a push by hand is counted there)
    if [ -z "$KEEP" ]; then
      journal_reach_plan local "refs/heads/$BR" "$h"
      [ "$(remote_was "$BR")" != "$h" ] || journal_reach_plan remote "refs/heads/$BR" "$h"
    fi
    remote_report "$BR"; remote_report master; remote_report "$second"
    show_incoming master "$BR"; backlog_note master "$BR"
    if [ "$KIND" = hotfix ] && g cat-file -e "$BR:CHANGELOG.md" 2>/dev/null; then echo "changelog check (built in): the CHANGELOG.md of $BR has entries under the heading of $VER (checked above; a refusal changes nothing)"; fi
    if g cat-file -e "$BR:CHANGELOG.md" 2>/dev/null; then echo "changelog of the merges (built in, before anything is tagged or pushed): the section of $VER in CHANGELOG.md on master$([ "$second" != develop ] || echo " and on develop") is the one of $BR; $([ "$second" = develop ] && echo "entries of develop that the merge puts into it are moved back under the unreleased heading, in their categories; any other difference refuses" || echo "any difference on master or on $second refuses"), and a refusal changes nothing"; fi
    ! has_answer finish_check || echo "finish check (release.finish_check, run in a copy of $BR once this plan is approved, before anything is merged, tagged or pushed; a non-zero exit refuses): $(answer_text finish_check)"
    gated=''
    if g remote get-url origin >/dev/null 2>&1; then   # the checks of the pull request at the head being released
      pr_checks_print
      rw=$(remote_was "$BR"); [ -z "$rw" ] || [ "$rw" = "$h" ] || echo "warning: origin/$BR was at ${rw:0:7} at the last fetch, not at the head ${h:0:7} that is released: those checks may be of an older commit (qargi release push, then wait for the checks)"
      case $PRC_STATE in
        invalid) pr_scope_refuse plan "the pull request identity of $BR is not valid: $PRC_WHY$(pr_unpushed)";;
        *) if [ -n "$CUT" ]; then step_gate finish ''; gated=1; fi   # what the cut does not cover comes first: its push that is not done yet explains a missing pull request
           checks_decide plan;;
      esac
    fi
    # with the attribution rule on, the rule and its keys are one more line of the token, as in the plan of push
    tok=$(printf '%s\n' "$PROJ" "$BR" "$h" "$second" "$(sha_of master)" "$(sha_of "$second")" "$KEEP" "$IGNORE_CHECKS" "$SD_LINE" "tag_sign=$([ -n "$TS_ON" ] && echo true || echo false)" "$PR_SCOPE" ${TRAILER_ON:+"$TRAILER_LINE"} ${TC_NOTES:+"$(task_check_digest)"} "${CHECKS_SEEN:-local}" | plan_token --basis "project:name branch:ref head:sha second:ref master:sha second-head:sha keep:label ignore-checks:label push-dest:name tag-sign:label pull-request:name${TRAILER_ON:+ trailer-policy:name}${TC_NOTES:+ task-checks:sha} checks:name" --verb "release finish" --target "$PROJ:$VER")
    if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi release finish $VER${HOTFIX:+ --hotfix}${KEEP:+ --keep}${IGNORE_SET:+ --ignore-checks \"$IGNORE_CHECKS\"} --plan $tok --approved \"...\")"; exit 0; fi
    [ -n "$gated" ] || step_gate finish "$tok"
    # the destination the approval covered, and with it whether finish pushes: under the cut the one its record keeps for a cut that pushes (none for a cut without
    # a push step), else the one this plan's token covers; the check right before the push holds origin to it
    if [ -n "$CUT" ]; then
      if jq -e '.steps | index("push") != null' "$CUTREC" >/dev/null 2>&1; then pdest=$(jq -c '.push_dest' "$CUTREC"); pfp=$(cut_get '.push_dest_fp // empty'); else pdest='' pfp=''; fi
    fi
    if [ -n "$pdest" ]; then
      g fetch -q origin || die "fetch failed"
      g rev-parse -q --verify "refs/remotes/origin/$BR" >/dev/null || die "$BR is not on origin: qargi release push $VER${HOTFIX:+ --hotfix} (CI must see what is released)"
      [ "$(g rev-parse "origin/$BR")" = "$h" ] || die "origin/$BR is not the local $BR: the pull request's checks ran on a different commit. Push it (qargi release push) and wait for the checks"
      for b in master "$second"; do
        if g rev-parse -q --verify "refs/remotes/origin/$b" >/dev/null; then
          g merge-base --is-ancestor "origin/$b" "$b" || die "$b is behind or differs from origin/$b: reconcile them first"
        fi
      done
      planned_scope=$PR_SCOPE
      pr_checks
      [ "$PRC_STATE" != invalid ] && [ "$PR_SCOPE" = "$planned_scope" ] || pr_scope_refuse apply "the pull request identity changed after the plan: nothing was merged or pushed"
      checks_decide apply
    else
      rn=$(remote_pass_note "$BR" "$h"); rn=${rn:+, and $rn}
      [ "$(local_pass "$BR")" = "$h pass" ] || die "the repository has no origin, so no CI${rn:-: the whole suite must have a passing run at the head of $BR (qargi release verify $VER${HOTFIX:+ --hotfix})}"
      echo "note: no origin remote, so no CI ran on $BR; the local whole-suite run stands in" >&2
    fi
    need_free master "$second"; need_free_wt "$BR"   # a clean worktree that qargi made for the fix may hold BR: it is removed below
    # release.finish_check: the project's last word before anything moves, in a copy of the branch head that is released; it comes before the stale record
    # is dropped, so a refusal leaves everything (the record, the tag it made) as it was
    if has_answer finish_check; then worktree "$h"; run_answer finish_check "$WT" "nothing was merged, tagged or pushed"; cleanup; fi
    if [ -n "${STALE_REC:-}" ]; then intent_drop "$KIND-$VER"; echo "note: an earlier finish of $VER stopped before anything reached origin or moved here; its tag and record are removed and this one starts again" >&2; fi
    m0=$(sha_of master); s0=$(sha_of "$second")
    rel_second_trailers "$s0"   # again at the commit that is merged into: the release branch can have moved while finish_check ran
    rm0=$(remote_was master); rs0=$(remote_was "$second"); rb0=$(remote_was "$BR")   # what origin has (fetched above): where the journal lines of the pushes start
    k1="$KIND-$VER-into-master"; k2="$KIND-$VER-into-${second//\//_}"
    # the second merge takes the master merge commit (the one that is tagged), not the branch: master then carries no merge commit that $second lacks.
    # A conflict in the second merge parks a worktree that holds a merge of that commit, so the commit is kept in a file beside it and a run with
    # --resolved uses the same one (a new merge of the branch into master would be another commit)
    mfile=$DA_STATE/conflicts/$PROJ-$k2.master; nm=''
    # the commit in the file is used only when it is what it says: a merge of exactly this master (m0) and this branch head (h), nothing else; a file
    # that says otherwise (hand-edited, left by another release, the commit gone) is removed and the merge is made anew
    if [ -f "$mfile" ]; then
      if read -r mi mh mm < "$mfile" && [ "$mi" = "$m0" ] && [ "$mh" = "$h" ] && [ "$(g rev-list --parents -n 1 "$mm" 2>/dev/null)" = "$mm $m0 $h" ]; then nm=$mm
      else rm -f -- "$mfile"; fi
    fi
    # the head the plan covered (h) is the one merged, not what the branch holds by now
    if [ -z "$nm" ]; then merge_step "$m0" "$h" "$k1" "Merge branch '$BR'" "refs/heads/$BR"; nm=$MERGED; fi
    # the tag carries the released section of the head that is released: a merge that changes it is refused before anything is recorded (finish_changelog)
    FC_DROP=''   # no bookkeeping file of this run yet: a refusal of the master merge removes nothing
    finish_changelog master "$nm" "$h" refuse
    merge_draft_gate "$m0" "$nm" "release finish" "$BR" "$k1"   # the merge as built carries no draft into master, a resolution by hand included
    rel_merge_trailers "$nm" "$m0" master "$k1"   # nor a refused attribution line: made now or kept from an earlier run, before the .master file is written (again)
    [ -f "$mfile" ] || FC_DROP=$mfile
    mkdir -p "$DA_STATE/conflicts"; printf '%s %s %s\n' "$m0" "$h" "$nm" > "$mfile"
    merge_step "$s0" "$nm" "$k2" "Merge tag '$VER' into $second" "tag $VER (the master merge commit ${nm:0:7})"
    # develop's copy of that section is the tag's too: entries of develop the merge put into it go back under the unreleased heading (a refusal removes the file this
    # run wrote above, FC_DROP, so it leaves nothing behind). An open release branch that takes a hotfix is held to it byte for byte (refuse): its own release brings that
    # section to develop, so a resolution that drops it (git checkout --ours CHANGELOG.md) would lose the notes of the hotfix there
    ns=$MERGED
    if [ "$second" = develop ]; then finish_changelog develop "$MERGED" "$nm" move; ns=$FC_COMMIT
    else finish_changelog "$second" "$MERGED" "$nm" refuse; fi
    merge_draft_gate "$s0" "$ns" "release finish" "$BR" "$k2"   # nor into the second target (the refusal removes this run's FC_DROP, as rel_exit does)
    rel_merge_trailers "$ns" "$s0" "$second" "$k2"
    # FC_DROP stays this run's until the push addresses are checked right before the push: a refusal there removes the bookkeeping file with the tag and the record
    # the intent record comes before the tag and the push: a death after the push is finished by the next run (release_finish_resume)
    PUSHED=''; [ -z "$pdest" ] || PUSHED=1   # the approved destination decides, not another reading of origin: the check right before the push holds origin to it
    # the secret scan of exactly the commits this finish puts on master (the tag is on the master merge, so its commits are master's) and on the second target
    # (gitflow.sh, secret_scan_gate): with a push from the tip origin has, asked live right now (where the push goes: at each push address when origin pushes
    # elsewhere than it fetches, so the branch is named); for a branch origin lacks from the commits origin has on any ref, else the whole history; with
    # no push from the branch here before the merge; a scan that does not
    # pass refuses (finish-secret-scan) before the intent record, the tag, the push or any ref (the exit handler removes this run's bookkeeping file, FC_DROP)
    sbm=$m0 sbs=$s0
    if [ -n "$PUSHED" ]; then
      remote_tip master; sbm=$(secret_scan_base "$RSTATE" "$RTIP" "$m0" master "$nm")
      remote_tip "$second"; sbs=$(secret_scan_base "$RSTATE" "$RTIP" "$s0" "$second" "$ns")
    fi
    secret_scan_gate "release finish" "master and $second here were not moved, and nothing was tagged or pushed" "master=$sbm..$nm" "$second=$sbs..$ns"
    if [ -n "$PUSHED" ]; then pr_confirm_finish; fi
    [ -z "$TS_ON" ] || ts_prepare   # release.tag_sign: the record in state prepared and the pending refs, then exit 4 (the owner signs; finish pushes under its own plan)
    intent_write "$KIND-$VER" "$(jq -nc --arg verb "$KIND:finish" --arg project "$PROJ" --arg name "$VER" --argjson pushed "$([ -n "$PUSHED" ] && echo true || echo false)" \
      --arg m0 "$m0" --arg rm0 "$rm0" --arg nm "$nm" --arg s2 "$second" --arg s0 "$s0" --arg rs0 "$rs0" --arg ns "$ns" --arg br "$BR" --arg h "$h" \
      --arg keep "$KEEP" --arg ig "$IGNORED" --arg igc "$IGNORE_CHECKS" --arg igf "$CHECKS_FOR" --arg lp "$LOCAL_PASS" --arg pr "$PR_SCOPE" --arg rb0 "$rb0" --arg k1 "$k1" --arg k2 "$k2" --arg dest "$pdest" --arg dfp "$pfp" \
      '{schema:1, verb:$verb, project:$project, name:$name, pushed:$pushed,
        refs:[{ref:"refs/heads/master", local_old:$m0, origin_old:$rm0, new:$nm, receipt:{state:"unknown"}}, {ref:("refs/heads/" + $s2), local_old:$s0, origin_old:$rs0, new:$ns, receipt:{state:"unknown"}},
              {ref:("refs/tags/" + $name), local_old:"", origin_old:"", new:"", commit:$nm, receipt:{state:"unknown"}}],
        ctx:{branch:$br, head:$h, second:$s2, keep:$keep, ignored:$ig, ignore_checks:$igc, checks_for:$igf, local_pass:$lp, pr_scope:$pr, rb0:$rb0, k1:$k1, k2:$k2, dest:$dest, dest_fp:$dfp}, done:[]}')"
    g tag -a "$VER" -m "$VER" "$nm"
    tagsha=$(g rev-parse "refs/tags/$VER")
    intent_update "$KIND-$VER" '.refs[2].new = $t' --arg t "$tagsha"
    # origin is read again right before the push, which names it: a push that goes to other addresses than the plan covered (or an origin added or removed since) is not
    # made, and what this run made here, the tag and the record, is removed (master and the second target were not moved)
    PDEST=$pdest PFP=$pfp
    if ! push_dest_held "$pdest" "$pfp" "master, $second and the tag $VER"; then
      intent_drop "$KIND-$VER"
      REFUSE_MORE="nothing was pushed, master and $second here were not moved, and the tag $VER and the record this run made are removed: run qargi release finish $VER${HOTFIX:+ --hotfix} again for a plan of the push to origin as it is now"
      refuse plan-stale moved=push-dest   # the exit handler removes this run's bookkeeping file (FC_DROP)
    fi
    FC_DROP=''
    if [ -n "$PUSHED" ]; then
      # all or none, and the push comes before any local branch moves. A push that exits non-zero may still have reached origin (the answer was
      # lost), so the record and the local tag stay: the next run asks origin and completes the finish, or drops the tag and starts over
      # the tag of the release by its name, held at the object this run made while git pushes it (push_hold); no other tag goes along
      push_journal_url ${SD_RAW[@]+"${SD_RAW[@]}"}   # the repository the journal lines name, read with the push addresses right before the push
      if ! push_hold "refs/tags/$VER" "$tagsha"; then
        [ -z "$PH_LOCK" ] || fail "the tag $VER is locked by $(lock_q "$PH_LOCK"): a git command running in $REPO holds it, or one that was killed left it. Nothing was pushed; the tag and the record of this finish are kept, and the lock file is left as it is. $(ref_lock_step "$PH_LOCK"), and run qargi release finish $VER${HOTFIX:+ --hotfix} again: it asks origin"
        fail "the tag $VER is not the one this run made (${tagsha:0:7}) any more, or another git process holds it: nothing was pushed; the tag and the record of this finish are kept, and the next run asks origin"
      fi
      prc=0; pout=$(g push --porcelain --no-progress --atomic --no-follow-tags origin "$nm:refs/heads/master" "$ns:refs/heads/$second" "refs/tags/$VER") || prc=$?
      push_unhold
      # the receipts of the push go into the record before anything is journaled, whatever its exit status: the moves it reported (updated), and what it did not
      ra=$(push_receipt "$pout" refs/heads/master "$rm0" "$nm"); rs=$(push_receipt "$pout" "refs/heads/$second" "$rs0" "$ns"); rt=$(push_receipt "$pout" "refs/tags/$VER" "" "$tagsha")
      intent_update "$KIND-$VER" '.refs[0].receipt = $a | .refs[1].receipt = $b | .refs[2].receipt = $c' --argjson a "$ra" --argjson b "$rs" --argjson c "$rt"
      if [ "$prc" != 0 ]; then
        [ -z "$pout" ] || printf '%s\n' "$pout" >&2
        die "the push reported a failure, and origin may hold the release anyway (master and $second here were not moved; the local tag $VER and the record of this finish are kept): run qargi release finish $VER${HOTFIX:+ --hotfix} again; it asks origin, then completes the finish or drops the tag and starts it over"
      fi
    fi
    release_finish_tail;;
  sign-tag)
    # the owner signs the tag of a prepared finish (ts_sign): only at the owner's own terminal, never in a member run or a nested call (exit 2)
    python3 -I "$RS" lead-only sign-tag || exit $?
    [ -n "$TS_ON" ] || { echo "qargi: release.tag_sign is not true for $PROJ: its release tags are made by release finish, not signed by the owner (the owner answers release.tag_sign, owner.principal and owner.application turn it on)" >&2; exit 2; }
    if [ -z "$SIGNKEY$SIGREQ$SIGFILE" ]; then
      if sign_on_host_off; then usage_die "release sign-tag needs --request, to write the request the owner signs on their signing machine, then --signature FILE, to take that signature in (owner.signing is request: no key signs on this host)"; fi
      usage_die "release sign-tag needs --key FILE: the owner's private key file (a security key's handle file or a passphrase-encrypted software key), to sign here; or --request, to write the request the owner signs on their signing machine, then --signature FILE, to take that signature in"
    fi
    SIGN_WAY=key; [ -z "$SIGREQ" ] || SIGN_WAY=request; [ -z "$SIGFILE_SET" ] || SIGN_WAY=signature
    [ "$SIGN_WAY" != key ] || sign_on_host_gate
    case $SIGNKEY in ''|/*) ;; *) SIGNKEY=$PWD/$SIGNKEY;; esac
    case $SIGFILE in ''|/*) ;; *) SIGFILE=$PWD/$SIGFILE;; esac
    intent_lock "$KIND-$VER"
    ts_is || fail "no finish of $VER${HOTFIX:+ (hotfix)} awaits the owner's signature: qargi release finish $VER${HOTFIX:+ --hotfix} prepares one (its plan, then --plan and the owner's words), and stops awaiting it"
    ts_sign;;
  step)
    [ -n "$STEPNAME" ] || usage_die "usage: qargi release step VERSION NAME [--evidence TEXT] [--again]"
    case $EVIDENCE in *[[:cntrl:]]*) usage_die "--evidence is one line of text";; esac
    [ "${#EVIDENCE}" -le 500 ] || usage_die "--evidence is at most 500 characters"
    [ -z "$EVIDENCE_SET" ] || printf '%s' "$EVIDENCE" | grep -q '[^[:space:]]' || usage_die "--evidence needs the text that shows the step was done"
    [ -f "$AFTERREC" ] && jq -e '.schema == 2 and (.steps | type == "array")' "$AFTERREC" >/dev/null 2>&1 \
      || die "no record of the after-steps of $VER for $PROJ (qargi release finish $VER records the steps of release.after_steps)"
    cur=$(jq -c --arg n "$STEPNAME" '[.steps[] | select(.name == $n)] | first // empty' "$AFTERREC")
    if [ -z "$cur" ]; then
      die "no after-step named '$STEPNAME' in the record of $VER; the steps: $(jq -r '[.steps[].name] | join("; ")' "$AFTERREC")"
    fi
    if [ "$(jq -r '.state' <<<"$cur")" = "done" ] && [ -z "$AGAIN" ]; then
      die "the step '$STEPNAME' of $VER is marked done already ($(jq -r '.done_at' <<<"$cur")); to record it again: qargi release step $VER '$STEPNAME' --again${EVIDENCE_SET:+ --evidence ...}"
    fi
    hint=$(jq -r '.evidence_hint' <<<"$cur")
    if [ -n "$hint" ] && [ -z "$EVIDENCE_SET" ]; then die "the step '$STEPNAME' needs evidence ($hint): qargi release step $VER '$STEPNAME' --evidence \"...\""; fi
    tm=$(now)
    # read, changed and written back under the lock: a step marked at the same moment is kept; the check that it is not done yet is made again inside
    # a failure is told in qargi's words, not jq's
    werr=$(mktemp) || die "could not make a temporary file"
    if ! after_rec_write --arg n "$STEPNAME" --arg t "$tm" --arg e "$EVIDENCE" --arg a "$AGAIN" \
      'if $a == "" and any(.steps[]; .name == $n and .state == "done") then error("the step was marked done meanwhile (--again records it again)") else (.steps[] | select(.name == $n)) |= (.state = "done" | .done_at = $t | .evidence = $e) end' "$AFTERREC" 2>"$werr"; then
      if grep -q 'marked done meanwhile' "$werr" 2>/dev/null; then
        rm -f "$werr"
        die "the step '$STEPNAME' of $VER was marked done by another command that was writing the step record at the same moment; look with qargi release status $VER, and run this again with --again to record it again"
      fi
      # a lock serialises the commands that write the record, so another command never makes the write fail; what does is a record or a
      # directory that cannot be written, a full disk, or a record that is not valid JSON; jq's own words are not shown
      detail=$(head -n 1 "$werr" 2>/dev/null); rm -f "$werr"
      case $detail in jq:*) detail='';; esac
      die "could not write the step record $AFTERREC${detail:+ ($detail)}: check that the record and its directory can be written and that the record is valid JSON (qargi release status $VER shows the steps)"
    fi
    rm -f "$werr"
    audit_log "release:step" "$PROJ $VER $STEPNAME"
    echo "marked done: $STEPNAME (release $VER, $tm${EVIDENCE:+, evidence: $EVIDENCE}); only the record changed, the command was not run"
    left=$(jq -r '[.steps[] | select(.state != "done")] | length' "$AFTERREC")
    echo "$left step(s) still pending (qargi release status $VER)";;
  assets)
    python3 -I "$RS" lead-only assets || exit $?
    rel_valid
    jq -e '(.release // {}) | has("assets_command")' "$af" >/dev/null 2>&1 || die "release.assets_command is not set for $PROJ: the command that builds the release files, run in a clean worktree of the tag (qargi project set $PROJ release.assets_command '[\"make\", \"dist\"]'; a command line or a list of words)"
    tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || die "$(tag_none): the release files are built from the tag"
    tag_owner_check assets   # under release.tag_sign: the owner's signed tag, by its id
    [ -z "$TAG_OID" ] || tc=$(g rev-parse "$TAG_OID^{commit}")
    if [ -e "$ASSETWT" ] || [ -f "$ASSETREC" ]; then
      [ -n "$RECREATE" ] || die "the release asset worktree of $VER exists already ($ASSETWT): its files may be signed; to build again from the tag: qargi release assets $VER --recreate"
      g worktree remove --force "$ASSETWT" >/dev/null 2>&1 || true; rm -rf "$ASSETWT" "$ASSETREC"
    fi
    g worktree prune
    mkdir -p "$(dirname "$ASSETWT")" "$DA_STATE/release"
    g worktree add -q --detach "$ASSETWT" "$tc" 2>/dev/null || die "could not make a worktree of tag $VER at $ASSETWT"
    acmd=()
    if [ "$(jq -r '.release.assets_command | type' "$af")" = array ]; then
      mapfile -d '' -t acmd < <(jq -j --arg v "$VER" '.release.assets_command[] | split("{version}") | join($v), "\u0000"' "$af")
    else acmd=(bash -c "$(jq -r '.release.assets_command' "$af")"); fi
    echo "building the release files of $PROJ $VER in a clean worktree of the tag (${tc:0:7}): $ASSETWT"
    echo "running: ${acmd[*]}"
    arc=0
    run_clean "$ASSETWT" env QARGI_RELEASE_VERSION="$VER" "${acmd[@]}" </dev/null || arc=$?
    [ "$arc" = 0 ] || die "release.assets_command failed (exit $arc); the worktree is left at $ASSETWT to look at (qargi release assets $VER --recreate starts again)"
    jq -n --arg p "$PROJ" --arg v "$VER" --arg c "$tc" --arg w "$ASSETWT" --arg t "$(now)" '{schema:1, project:$p, version:$v, commit:$c, worktree:$w, at:$t}' > "$ASSETREC"
    audit_log "release:assets" "$PROJ $VER"
    made=$( { git -C "$ASSETWT" ls-files --others; git -C "$ASSETWT" ls-files --modified; } | sort -u)
    echo "the release files are in $ASSETWT ($(printf '%s' "$made" | grep -c . || true) file(s) made or changed by the command):"
    printf '%s\n' "$made" | head -n 30 | sed -e '/^$/d' -e 's/^/  /'
    if sign_configured && sign_on_host_off; then echo "next: qargi release sign $VER --request   (writes the request for the signature of $LISTNAME, the list of the files of release.assets in this worktree; then --signature FILE, then qargi release publish $VER)"
    elif sign_configured; then echo "next: qargi release sign $VER   (signs $LISTNAME, the list of the files of release.assets in this worktree, here or by --request; then qargi release publish $VER)"
    else echo "next: qargi release publish $VER   (release.assets and --asset FILE or --asset-dir DIR name the files; relative names are taken in this worktree)"; fi;;
  sign)
    # the release files are signed as one list, LISTNAME (lib/release_sign.py list_text: the tag object, its commit, and the name and sha256 of every
    # file of release.assets): here with the owner's key (the default), or on the owner's signing machine from a request (--request, then --signature FILE)
    python3 -I "$RS" lead-only || exit $?
    sign_configured || { echo "qargi: signing is not enabled for this project (set release.sign in the project answers)" >&2; exit 2; }
    [ -n "$SIGREQ$SIGFILE_SET" ] || sign_on_host_gate     # a key signs here only without owner.signing request: before the answers' key, the terminal or the tool are looked at
    python3 -I "$RS" config "$af" --need-sign || fail "the answers of $PROJ do not hold a usable release.sign"
    if g rev-parse -q --verify "refs/tags/$VER" >/dev/null; then tag_owner_check sign; fi   # under release.tag_sign: the owner's signed tag, by its id
    sign_gate; [ -z "$SG_WHY" ] || die "$SG_WHY"
    case $SIGFILE in ''|/*) ;; *) SIGFILE=$PWD/$SIGFILE;; esac
    tc=$(g rev-parse "refs/tags/$VER^{commit}")
    toid=${TAG_OID:-$(g rev-parse "refs/tags/$VER")}
    [ "$(g cat-file -t "$toid")" = tag ] || fail "the tag $VER is not an annotated tag: the list of the release files names the tag object, which a lightweight tag does not have (git tag -a makes one)"
    sroot=$(sign_root)
    ns=$(python3 -I "$RS" namespace)   # fixed (qargi-release-file/1): no answer names it, so a file signature is never valid as a tag or a grant
    key=$(jq -r '.release.sign.key // empty' "$af"); key=${key/#\~/$HOME}
    mkdir -p "$DA_STATE/release"
    ftmp=$(mktemp -d) || fail "could not make a temporary directory"
    {
      echo "project $PROJ, $KIND $VER"
      echo "the tag $VER is the object $toid on $tc (the release files are built from it)"
      [ -z "$TAG_OID" ] || echo "the tag $VER is the owner's signed tag object $TAG_OID, verified by its id"
      echo "from $sroot"
    } > "$ftmp/lines"
    if [ -n "$SIGREQ" ]; then
      # the request: the list built now, written with the request file into LISTREQDIR and recorded in LISTREQ; nothing is signed and nothing is written beside
      # the release files. An open request whose files are as listed is shown again as it was written (the same bytes)
      rc=0
      out=$(python3 -I "$RS" list-request --af "$af" --repo "$REPO" --root "$sroot" --project "$PROJ" --version "$VER" --kind "$KIND" --tag-oid "$toid" --commit "$tc" \
        --state "$LISTREQ" --dir "$LISTREQDIR" --lines "$ftmp/lines") || rc=$?
      if [ "$rc" != 0 ]; then [ "$rc" != 2 ] || exit 2; fail "no request was written or recorded"; fi
      psha=$(jq -r .payload_sha256 <<<"$out")
      [ "$(jq -r .reused <<<"$out")" = true ] || audit_log "release:sign-request" "$PROJ $VER list $psha"
      jq -r '.show[]' <<<"$out"
      if [ "$(jq -r .reused <<<"$out")" = true ]; then echo "the signature request of the release files of $PROJ $VER is open already, shown again as it was written: $LISTREQDIR"
      else echo "the signature request of the release files of $PROJ $VER is written: $LISTREQDIR"; fi
      echo "  $LISTNAME            the payload: the list of $(jq -r '.listed | length' <<<"$out") file(s), exactly the bytes to sign, sha256 $psha (sha256sum -c checks files against it)"
      echo "  $LISTNAME.request    what the checker on the signing machine reads (not signed)"
      echo "  open until $(jq -r .expires <<<"$out"); nothing was signed, and nothing was written beside the release files"
      echo "copy it to the signing machine, with the copy started there and agent forwarding off: scp -o ForwardAgent=no -r HOST:$(printf '%q' "$LISTREQDIR") ."
      echo "check and sign it there: qargi-sign-check sign $(basename "$LISTREQDIR") --remote URL --key STUB (it ends with ssh-keygen -Y sign -f STUB -n $ns $LISTNAME); copy $LISTNAME.sig back"
      echo "next: qargi release sign $VER --signature FILE (the $LISTNAME.sig the owner made)"
      exit 0
    fi
    signrc=0
    if [ -n "$SIGFILE_SET" ]; then
      # the owner's signature of the open request, made elsewhere (release_sign.py list-accept: the request open and made for this tag object, every listed file
      # as it was listed, then lib/owner_sig.py accept()); the list and its .sig are then written beside the release files. A refusal changes nothing
      origin=request
      arc=$(python3 -I "$RS" list-accept --af "$af" --repo "$REPO" --root "$sroot" --project "$PROJ" --version "$VER" --tag-oid "$toid" --commit "$tc" \
        --state "$LISTREQ" --sign-state "$SIGNREC" --signature "$SIGFILE" --out "$ftmp/signed") || signrc=$?
      [ "$signrc" != 2 ] || exit 2
      [ "$signrc" = 0 ] || fail "nothing was signed or recorded: the signature of the release files of $VER is as it was"
      if [ "$(jq -r '.same // false' <<<"$arc")" = true ]; then
        echo "the list $LISTNAME of $VER is signed already with this signature (taken in at $(jq -r '.used_at' "$LISTREQ")), verified again just now; nothing was changed"
        exit 0
      fi
      signers_warn "$arc"
      echo "took in the owner's signature of the list $LISTNAME (payload sha256 $(jq -r .payload_sha256 <<<"$arc"); $(jq -r '.key_type + " " + .key_fingerprint + ", " + .note' <<<"$arc"))"
    else
      # the passphrase, or the security key's PIN, is typed on the person's terminal, so a stdin that is no terminal (a pipe, a file, an agent's tool) is refused
      [ -t 0 ] || die "release sign needs a terminal on stdin: ssh-keygen asks for the key's passphrase (or the security key's PIN) there, and it must be you who types it. Run it in your own terminal, or sign on your signing machine: qargi release sign $VER --request"
      [ -n "$key" ] || fail "release.sign.key is not set for $PROJ, so the list cannot be signed here: the owner signs it on their signing machine (qargi release sign $VER --request, then --signature FILE)"
      [ -f "$key" ] || fail "release.sign.key: $key is not a file"
      origin=key
      rm -f "$SIGNREC"
      # the owner's signature of the list (lib/owner_sig.py sign(), through release_sign.py sign-list): the installed code, the fixed key tool, an environment
      # built from nothing (no agent, askpass or security key provider), the key listed for owner.principal in the owner signers file; each file read once,
      # and the list shown before the key is asked
      echo "signing the list $LISTNAME of the release files of $PROJ $VER with the owner key $key (namespace $ns); the key asks for its passphrase, or its touch and PIN, on this terminal"
      python3 -I "$RS" sign-list --af "$af" --repo "$REPO" --root "$sroot" --key "$key" --lines "$ftmp/lines" --out "$ftmp/signed" \
        --project "$PROJ" --version "$VER" --tag-oid "$toid" --commit "$tc" || signrc=$?
      [ "$signrc" != 2 ] || exit 2
      [ "$signrc" != 0 ] || signers_warn "$(jq -c '.receipt' "$ftmp/signed" 2>/dev/null)"
    fi
    vrc=none
    if [ "$signrc" = 0 ] && jq -e '.release.sign.verify_command' "$af" >/dev/null 2>&1; then
      mapfile -d '' -t vcmd < <(jq -j '.release.sign.verify_command[] | ., "\u0000"' "$af")
      echo "verifying: ${vcmd[*]}"
      # after the signing has ended, confined (release_sign.py verify-run): no owner key, device, agent, terminal or network; the signed files read-only
      python3 -I "$RS" verify-run --root "$sroot" --repo "$REPO" --key "$key" -- "${vcmd[@]}" && vrc=0 || vrc=$?
    fi
    res=$(python3 -I "$RS" record --state "$SIGNREC" --repo "$sroot" --af "$af" --project "$PROJ" --version "$VER" --commit "$tc" --tag-oid "$toid" --origin "$origin" \
      --sign-rc "$signrc" --verify-rc "$vrc" --signed "$ftmp/signed") || true
    audit_log "release:sign" "$PROJ $VER ${res:-failed}$([ "$origin" = key ] || echo " by request")"
    case ${res:-} in
      ok) if [ "$origin" = request ]; then   # the request is used once: taken in again, only this signature verifies (list-accept, from the record alone)
            jq --arg t "$(now)" '.used_at = $t' "$LISTREQ" > "$LISTREQ.tmp" && chmod 600 "$LISTREQ.tmp" && mv "$LISTREQ.tmp" "$LISTREQ" || fail "the signature is recorded, and the request could not be marked used ($LISTREQ)"
            # its directory is for the signing machine only: once used nothing reads it, and a move of the lead (lead move-check) must not see it as open
            [ ! -e "$LISTREQDIR" ] || rm -rf -- "$LISTREQDIR" || echo "qargi: warning: could not remove the used signature request $LISTREQDIR" >&2
          else rm -rf "$LISTREQ" "$LISTREQDIR"; fi   # a list signed here has its own time: an open request fits nothing any more
          echo "signed$([ "$vrc" = none ] && echo " (release.sign.verify_command is not set, so nothing verified it)" || echo " and verified"): the list $LISTNAME of $VER of $PROJ is recorded (${SIGNREC#"$DA_STATE/"})"
          echo "release publish attaches $LISTNAME and $LISTNAME.sig with the files the list names, and nothing else; then: qargi release publish $VER";;
      verify-failed) fail "the signature was made, but verify_command exited $vrc: the signature is not recorded as ok (fix it and sign again)";;
      *) fail "signing failed: nothing is recorded as signed";;
    esac;;
  publish)
    [ -n "$(repo_slug)" ] || refuse project-no-url verb="release publish" project="$PROJ"
    tc=$(g rev-parse -q --verify "refs/tags/$VER^{commit}" 2>/dev/null) || die "$(tag_none)"
    tag_owner_check publish   # under release.tag_sign: the owner's signed tag, by its id, and below the same id at the publication repository
    [ -z "$TAG_OID" ] || tc=$(g rev-parse "$TAG_OID^{commit}")
    python3 -I "$RS" config "$af" || die "the release answers of $PROJ are not valid (qargi project validate $PROJ)"
    notes=$(mktemp "$DA_STATE/.release-notes.XXXXXX")
    # the notes: --notes-file, else the answer release.notes_file, else the VER section of CHANGELOG.md at the tag
    nfile=$NOTES_OPT
    [ -n "$nfile" ] || { nfile=$(jq -r '.release.notes_file // ""' "$af"); nfile=${nfile//\{version\}/$VER}; }
    if [ -n "$nfile" ]; then
      out=$(python3 -I "$RS" resolve "$REPO" "$nfile") || die "the notes file cannot be used"
      IFS=$'\t' read -r _ nabs nrel <<<"$out"
      cp "$nabs" "$notes"
      grep -q '[^[:space:]]' "$notes" || die "the notes file $nrel is empty: nothing to publish"
      # the lead's own notes are never rewritten: over the limit of a release page they are refused here, before anything is created
      read -r nchars nlimit < <(python3 -I "$RN" size "$notes") || fail "could not measure the notes file $nrel"
      if [ "$nchars" -gt "$nlimit" ]; then
        # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
        REFUSE_MORE="the notes file $nrel ($([ -n "$NOTES_OPT" ] && echo "--notes-file" || echo "the answer release.notes_file")) has $nchars characters; GitHub.com refuses a release body over $nlimit. Nothing was published"
        refuse release-notes-too-long verb="release publish" chars="$nchars" limit="$nlimit"
      fi
      nsrc="the file $nrel"
    else
      g show "$tc:CHANGELOG.md" > "$notes" 2>/dev/null || die "the tagged commit of $VER has no CHANGELOG.md to take the notes from"
      sect=$(bash "$(dirname "$0")/changelog_section.sh" "$VER" "$notes" "$(jq -r '(.release? // {}).changelog.released // ""' "$af")" 2>/dev/null) || die "tag $VER: no changelog section for $VER in CHANGELOG.md at the tagged commit (it is missing or empty): nothing to publish"
      printf '%s\n' "$sect" > "$notes"
      nsrc="the $VER section of CHANGELOG.md at the tag"
      # over the limit of a release page the section is shortened (lib/release_notes.py, the same rule as the release workflow): what is
      # shown below, hashed into the token and sent is the shortened text; the link to the full list is of repo.url when it is https
      nurl=$(jq -r '.repo.url // ""' "$af"); nurl=${nurl%/}; nurl=${nurl%.git}; [[ $nurl == https://* ]] || nurl=''
      nfit=$(mktemp "$DA_STATE/.release-notes.XXXXXX")
      out=$(python3 -I "$RN" fit "$notes" "$nfit" --version "$VER" --tag "$VER" ${nurl:+--repo-url "$nurl"}) || { rm -f "$nfit"; fail "could not fit the notes of $VER to a release page"; }
      mv "$nfit" "$notes"
      read -r nkind nlimit nchars norig nshown nhidden ntotal <<<"$out"
      [ "$nkind" = whole ] || nsrc+=", shortened to $nchars of its $norig characters because a GitHub release holds at most $nlimit: $nshown of its $ntotal entries are shown, $nhidden are not, and the notes say where the full list is"
    fi
    # the assets: release.assets, every --asset and every file of --asset-dir, each a regular file inside the release asset worktree (qargi release assets)
    # or the repository (relative names are taken in the asset worktree when there is one), or inside another worktree of the repository (a full path);
    # attached by the same gh release create. Each is read once into a private snapshot directory (UPSNAP, mode 0700), and the hashes of the plan, the
    # check of the signature and the upload all use those copies: a file that changes after it was read is not what is uploaded
    asset_wt
    UPSNAP=$(mktemp -d "$DA_STATE/.release-upload.XXXXXX") && chmod 700 "$UPSNAP" || fail "could not make the upload snapshot directory"
    aargs=(assets --af "$af" --version "$VER" --base "${AWT:-$REPO}" --root "$REPO" --snapshot "$UPSNAP")
    while IFS= read -r w; do [ -z "$w" ] || aargs+=(--root "$w"); done < <(g worktree list --porcelain | sed -n 's/^worktree //p')
    for a in "${ASSETS[@]}"; do aargs+=(--asset "$a"); done
    for a in "${ASSET_DIRS[@]}"; do aargs+=(--asset-dir "$a"); done
    # with release.sign the signed list and its signature are attached too (the check below wants them as signed; every other asset must be in the list)
    if sign_configured; then
      for a in "${AWT:-$REPO}/$LISTNAME" "${AWT:-$REPO}/$LISTNAME.sig"; do [ ! -f "$a" ] || aargs+=(--asset "$a"); done
    fi
    assets=(); ahash=
    out=$(python3 -I "$RS" "${aargs[@]}") || die "an asset cannot be used; nothing was published"
    if [ -n "$out" ]; then
      while IFS=$'\t' read -r h abs rel; do
        assets+=("$abs"); ahash+="$h $rel"$'\n'
      done <<<"$out"
    fi
    title="$PROJ $VER"
    gh_release_state "$VER"
    case $GHS in
      found) die "tag $VER already has a GitHub release: nothing to publish";;
      nogh) echo "note: gh is not installed, so whether GitHub has a release for tag $VER was not checked; applying needs it" >&2;;
      noauth) echo "note: gh is not authenticated, so whether GitHub has a release for tag $VER was not checked; applying needs it (gh auth login)" >&2;;
      unchecked) echo "note: could not ask GitHub whether tag $VER has a release (${GHWHY:-no answer})" >&2;;
    esac
    # under release.tag_sign the release is created for the tag the publication repository holds: it must be the owner's signed object verified here
    if [ -n "$TAG_OID" ]; then
      pub_tag
      case $PT_STATE in
        found) if [ "$PT_OID" != "$TAG_OID" ]; then
                 # shellcheck disable=SC2034  # REFUSE_MORE is read by refuse (lib/gitflow.sh)
                 REFUSE_MORE="the tag $VER at the publication repository $(repo_slug) is the object $PT_OID, not the owner's signed tag $TAG_OID verified here: a release created there would be of another tag. Nothing was published. Find out how it got there; the release is published once the publication repository holds $TAG_OID"
                 refuse tag-foreign verb="release publish" tag="$VER"
               fi;;
        absent) fail "the publication repository $(repo_slug) has no tag $VER: the release is created for a tag that is there (qargi release finish $VER pushes it). Nothing was published";;
        *) echo "note: could not ask the publication repository $(repo_slug) which object its tag $VER is (${PT_WHY:-no answer}); applying needs it" >&2;;
      esac
    fi
    # when the project signs its releases, nothing is published before the signature of this tag is recorded ok, the signed files are as signed and
    # the owner's signature of each verifies now (release_sign.py check: owner_sig verify() of the snapshot's copies, against the signers file as it is now)
    signline=''; stok=''
    if sign_configured; then
      check_receipt
      signline=$(python3 -I "$RS" check --state "$SIGNREC" --repo "$(sign_root)" --af "$af" --commit "$tc" --tag-oid "${TAG_OID:-$(g rev-parse -q --verify "refs/tags/$VER")}" \
        --upload "$UPSNAP" --receipt "$CHKRCPT") \
        || die "awaiting signature: $signline. Sign $VER first ($(if sign_on_host_off; then echo "on your signing machine: qargi release sign $VER --request, then --signature FILE"; else echo "qargi release sign $VER in your terminal, or on your signing machine: --request, then --signature FILE"; fi)); nothing was published"
      signers_warn "$(cat "$CHKRCPT")"
      stok=$(sha256sum < "$SIGNREC")
    fi
    # the lines: project, version, tag commit, notes hash, title, one line for each asset (ahash ends in a newline, so the line it leaves is empty: one more), the signature record's hash
    alabels=''; an=$(grep -c '' <<<"$ahash"); while [ "$an" -gt 0 ]; do alabels+=' asset:label'; an=$((an - 1)); done
    # under release.tag_sign one more line, the tag object's id (tag-object): the approval is of the owner's signed tag, not only of its commit
    tok=$( { printf '%s\n%s\n%s\n%s\n%s\n%s\n%s\n' "$PROJ" "$VER" "$tc" "$(sha256sum < "$notes")" "$title" "$ahash" "$stok"; [ -z "$TAG_OID" ] || printf '%s\n' "$TAG_OID"; } \
          | plan_token --basis "project:name version:name tag:sha notes:sha title:name${alabels} signature:sha${TAG_OID:+ tag-object:sha}" --verb "release publish" --target "$PROJ:$VER")
    echo "publish the GitHub release of tag $VER of $PROJ: tag at ${tc:0:7} ($(g log -1 --format=%s "$tc"))"
    if [ -n "$TAG_OID" ]; then
      echo "  the tag $VER is the owner's signed tag object $TAG_OID (release.tag_sign), verified by its id just now ($(jq -r '.principal // empty' <<<"$TAG_RCPT"), $(jq -r '.key_fingerprint // empty' <<<"$TAG_RCPT")); the token covers that id"
      [ "$PT_STATE" != found ] || echo "  the publication repository $(repo_slug) holds the same object for its tag $VER (asked just now); the apply asks again before and after it creates the release"
    fi
    echo "notes ($nsrc):"
    sed 's/^/  | /' "$notes"
    if [ "${#assets[@]}" -gt 0 ]; then
      echo "assets (${#assets[@]}), attached by the same gh release create from a private snapshot of them ($UPSNAP: what is hashed, checked and uploaded is the copy):"
      sed 's/^\([0-9a-f]*\) /  | \1  /' <<<"${ahash%$'\n'}"
    fi
    [ -z "$signline" ] || echo "signature: $signline"
    echo "run: $GH -R $(repo_slug) release create $VER --verify-tag --title \"$title\" --notes-file NOTES$([ "${#assets[@]}" -eq 0 ] || printf ' %s' "${assets[@]}")"
    echo "(--verify-tag: the tag must already be on origin; NOTES holds the text above)"
    if [ -z "$APPROVED" ]; then echo "plan token: $tok   (apply with: qargi release publish $VER --plan $tok --approved \"...\")"; exit 0; fi
    need_plan "$tok"
    case $GHS in
      missing) ;;
      nogh) die "gh is not installed: create the release by hand, or run the release workflow by hand with this tag";;
      noauth) die "gh is not authenticated (gh auth login); nothing was published";;
      *) die "could not ask GitHub whether tag $VER has a release (${GHWHY:-no answer}); nothing was published";;
    esac
    [ -z "$TAG_OID" ] || [ "$PT_STATE" = found ] || fail "could not ask the publication repository $(repo_slug) which object its tag $VER is (${PT_WHY:-no answer}): nothing was published"
    out=$(ghq -R "$(repo_slug)" release create "$VER" --verify-tag --title "$title" --notes-file "$notes" "${assets[@]}" 2>&1 </dev/null) || die "gh release create failed for tag $VER: $out"
    if [ -n "$TAG_OID" ]; then
      # the tag could have been replaced there between the question and the release: asked again, and a release of another object is said loudly
      pub_tag
      [ "$PT_STATE" = found ] && [ "$PT_OID" = "$TAG_OID" ] \
        || fail "the release of $VER was created ($out), and the publication repository $(repo_slug) now gives its tag $VER as ${PT_OID:-$PT_STATE}${PT_WHY:+ ($PT_WHY)}, not the owner's signed tag $TAG_OID: the release may be of another tag. Look at it (gh release view $VER -R $(repo_slug)) and delete it if so"
      ts_publish_receipt
    fi
    audit_log "release:publish" "$PROJ $VER${assets[0]:+ (${#assets[@]} asset(s))}${TAG_OID:+ tag object $TAG_OID}"
    echo "published the release of tag $VER: $out"
    cut_next;;
  site)
    [ -z "$HOTFIX" ] || die "--hotfix does not belong to release site: the site is built from the tag VERSION, whatever made it"
    release_site_run
    cut_next;;
  *) usage_die "usage: qargi release plan|start|status|verify|fix|push|finish|sign-tag|step|assets|sign|publish|site VERSION [--hotfix] [--project P]";;
esac
