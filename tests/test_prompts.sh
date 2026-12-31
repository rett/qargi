#!/usr/bin/env bash
# The rules a member's prompt states, each once and in the place that owns it: the contract (contract/), the role texts
# (roles/*/ROLE.md), the packs a member loads and the runtime addenda. A rule that moves or is stated twice fails here.
# Run: tests/test_prompts.sh
set -u
cd "$(dirname "$0")/.." || exit 1
# shellcheck source=hermetic.sh
. tests/hermetic.sh
fail=0
# shellcheck source=fixtures.sh
. tests/fixtures.sh
C=contract/core.md W=contract/write.md RO=contract/read-only.md   # the core every member gets, and the part of each class
has() { tr '\n' ' ' < "$1" | tr -s ' ' | grep -qiE -- "$2"; }   # has FILE PATTERN: the file holds the pattern, line breaks read as spaces (case ignored)
# the files a member's prompt is made of, apart from the contract
OTHERS=(roles/*/ROLE.md agents/member.body.md packs/skills/*/SKILL.md lib/providers/claude-code/local-run.md)

# P1: reports and commit messages are written with the file tool; the shell is not a fallback
has $W 'file-writing tool' && has $W 'git commit -F FILE' && has $RO 'file-writing tool' && ok "the contract says to write outputs and commit messages with the file tool and commit with -F FILE" || no "the contract names the file tool and git commit -F FILE"
! has $W 'use the shell' && ! has $RO 'use the shell' && ! has $W 'shell \(a heredoc\)' && ok "the contract does not send a refused write tool to the shell" || no "the contract still falls back to a shell heredoc"
has $RO 'final message' && ok "the contract says a read-only role whose file tool is refused reports in its final message" || no "the contract names the final-message fallback"
has $C 'guard refusal is a result' && ok "the contract says a guard refusal is reported, not worked around" || no "the contract says to report a guard refusal"
rest=$(grep -liE 'heredoc|commit -F|-F FILE|cuts a command' "${OTHERS[@]}" || true)
[ -z "$rest" ] && ok "no other prompt text repeats the heredoc and commit-message rules" || no "these texts repeat a rule the contract states: $rest"
if python3 -I -c 'import json,sys; sys.exit("heredoc" in json.load(open("lib/providers/claude-code.json"))["notes"]["member-out"])'; then ok "the member-out note does not name a heredoc"; else no "the member-out note still names a heredoc"; fi

# P2: a member never stashes and is told what to do instead; no text sends it to a WIP commit
has $W 'git worktree add' && has $W 'git restore' && has $W 'nothing to set aside' && ok "the contract says how to see BASE and how to drop an experiment instead of stashing" || no "the contract names git worktree add and git restore"
! has $W 'WIP' && ! grep -qE 'WIP commit|git stash' "${OTHERS[@]}" && ok "no prompt text sends a member to a WIP commit or repeats the stash rule" || no "a WIP commit or a stash rule is still stated outside the contract's one sentence"

# P3: SCOPE is one instruction (stay inside; BLOCKED naming the path; the rest in noticed_not_acted_on), checked by `review check`
has $W 'SCOPE lists the only paths' && has $W 'git diff --name-only BASE_SHA' && has $W 'report BLOCKED naming the path' && has $W 'noticed_not_acted_on' && ok "the contract gives one SCOPE instruction: compare, BLOCKED naming the path, noticed_not_acted_on" || no "the contract's SCOPE instruction"
! grep -rqE 'Needs from the lead|SCOPE is a hard limit' contract packs/skills roles agents && ok "no second SCOPE instruction (Needs from the lead, a hard limit) is left" || no "a second SCOPE instruction is left"
! grep -qE 'Stay inside SCOPE' packs/skills/gitflow-member/SKILL.md && ok "gitflow-member leaves SCOPE to the contract" || no "gitflow-member repeats the SCOPE rule"

# P9: the manifest's required keys are named in the output format and shown in the example
req=$(python3 -I -c 'import re; t=open("contract/write.md").read(); m=re.search(r"required keys: (.*?)Other keys", t, re.S); print(" ".join(re.findall(r"\b(status|base|done|gates|commits|scope|touched_paths)\b", m.group(1))))')
want="status base done gates commits scope touched_paths"
[ "$req" = "$want" ] && ok "the output format names the required manifest keys ($want)" || no "required keys in the output format: '$req'"
if python3 -I -c 'import json,sys; m=json.load(open("contract/manifest.example.json")); sys.exit(0 if all(k in m for k in sys.argv[1:]) and m["status"] in ("DONE","BLOCKED") and m["gates"] and m["commits"] else 1)' $want; then ok "contract/manifest.example.json is valid and holds every required key"; else no "contract/manifest.example.json is missing a required key"; fi

# P4: claims and cadence
has $W 'Record each check in `log.txt`' && has $W 'Report only what you ran' && has $W '`not run` with the reason, never `pass`' && has $RO 'Report only what you ran' && has $RO 'only reasoned about, as `not run` with the reason, never failed or passed' && ok "the contract says to log each check, report only what was run, and that an unrun check is not run, never pass" || no "the contract's rule on recording and claiming checks"
has $W 'commit it before starting the next' && has $W 'independently reviewable and buildable' && ok "the contract says to commit each checked change before the next" || no "the contract's commit-as-you-go rule"
has $W 'supplied by the lead in TASK only' && has $W 'exact BASE_SHA and matching check and input definitions' && has $W 'reference, SHA and provenance in report deviations\[\]' && has $W 'never gates\[\] pass' && ok "baseline evidence is bound to the SHA and definitions and reported as context" || no "baseline evidence binding"
has $W 'DONE verbatim on final HEAD' && has $W 'rerun it after any later change' && has $W 'Members do not run the whole suite' && has $RO 'members do not run the whole suite' && has $W 'Repository or profile required whole-project lint' && ok "final DONE and lint authority are explicit" || no "final DONE or lint authority"

# P4b: the rules the contract held for every class before it was split stay in both class parts (adapted to a run that writes nothing): lint and the
# secret scan, coordinator-only gates, TMPDIR, no stash, the profile's example rules and no skipped check
for k in 'without a profile lint gate' 'qargi secret-scan --project PROJECT --range BASE_SHA..HEAD' 'coordinator-only gates are' 'Never assign TMPDIR' 'git stash' 'follow profile example rules' 'skip a test or check to make DONE pass|skip a check to make DONE pass'; do
  has $W "$k" && has $RO "$k" && ok "both class parts of the contract hold: $k" || no "a class part of the contract lacks: $k"
done
has $RO 'run the applicable pack, profile and repository lint' && has $RO 'Under `# Checked`, record a check your card or box prevents, or you only reasoned about, as `not run` with the reason, never failed or passed; one that runs and fails as failed; a secret scan not run, skipped or not passing always as failed' \
  && has $W 'is a failed check, never `not run` or `pass`' \
  && ok "the read-only part has a reviewer run the lint and the secret scan, and record under # Checked what the card or the box prevents as not run and a missing scan as failed" || no "the read-only part's lint and secret-scan rule"

has $RO 'Recorded by qargi for this run.*SECRET_SCAN=.*qargi ran the scan before you started' \
  && has $RO 'Quote that whole line once under `# Checked` and do not run the scan yourself' \
  && has $RO 'Report any recorded verdict other than a pass as failed' \
  && ok "a reviewer quotes the recorded secret scan without rerunning it" || no "the recorded secret scan rule"

# P5: one review vocabulary, in every text that describes a report
F=contract/read-only.md
has $F 'severity high\|medium\|low' && has $F '# Checked' && has $F 'ends with one line: `verdict: accept` or `verdict: revise`' && ok "the output format gives the report shape: severity high|medium|low, # Checked, a last verdict line" || no "the output format's read-only paragraph"
for f in roles/review/ROLE.md packs/skills/review-findings/SKILL.md provision/role-seeds/review/reference/conventions/findings.md; do
  has $f '`verdict: accept` or `verdict: revise`' && has $f 'medium' && has $f '# Checked' && ok "$f uses the report words: high/medium/low, # Checked, the verdict line" || no "$f does not use the report words"
done
has provision/role-seeds/review/reference/workflow/workflow.md 'last line `verdict: accept` or `verdict: revise`' && ok "the review workflow ends the report with the verdict line" || no "the review workflow names the verdict line"
bad=$(grep -rlE 'CONFIRMED|PLAUSIBLE|not ready|ready with changes|High, Medium|\*\*High' roles packs/skills provision/role-seeds contract agents skills || true)
[ -z "$bad" ] && ok "no review text keeps another vocabulary (CONFIRMED, PLAUSIBLE, not ready, ready with changes, capitalised severities)" || no "another review vocabulary in: $bad"

# P6: the sign-off is one command, which prepares the run, gives it a full task block, checks its report and closes it. Its recipe is
# checkpoint.md, which step 4 of the flow skill loads: what each end of the command asks of the lead, and when a join needs a sign-off of its own
FL=skills/qargi-flow/checkpoint.md FS=skills/qargi-flow/SKILL.md FR=lib/feature_review.sh
has $FL '`qargi feature review NAME` writes the brief, gets an independent report on exactly this head' && has $FL 'Revise.{1,3} .exit 1.:' && has $FL 'Exit 4.{1,3}: the reviewer is a member of your own session' && has $FL '`signoff-not-taken`' \
  && has $FL 'only when a conflict was resolved by hand or work was added' && has $FR '--role review --profile advisor' && has $FR "'%q review check \.\./out --lead' .[$]QARGI_TOOL/bin/qargi" && has $FR '--done "[$]check"' \
  && ok "the recipe of the sign-off is one command, says what each of its ends asks for and when a join needs one" || no "the sign-off recipe of qargi-flow"
# the sign-off comes before the one whole-suite run: the step gives the order, the brief says that no suite verdict exists yet
step4=$(grep '^4\. ' $FS)
grep -qE 'load `checkpoint\.md`.*`qargi feature sync NAME`.*advisor sign-off of exactly that head.*`qargi feature verify NAME`.*`qargi feature finish NAME` at once' <<<"$step4" \
  && ok "step 4 of qargi-flow loads checkpoint.md and orders sync, sign-off, verify, finish" || no "step 4 of qargi-flow does not give the order sync, sign-off, verify, finish: $step4"
has $FR 'it runs after your verdict' && has lib/signoff.py 'Do not run the whole suite' && has $FL 'The verdict passes no failed check and is no approval' \
  && ok "the brief of the sign-off says that the whole suite runs after the verdict, and the verdict passes no failed check" || no "the sign-off recipe: the suite runs after the verdict, which passes no check"
has $FS 'Never start a whole run on a head that was not reviewed, and never rehearse the whole suite' \
  && ok "no whole run on an unreviewed head, no rehearsal" || no "the rules on whole runs in qargi-flow"
# after a failed whole-suite run the lead may run the same head again: no text of the flow asks for a new commit first
for f in $FS $FL docs/flow/git-flow.md; do
  has $f 'look at the failure first' && has $f 'may run (the suite again on )?the same head' && has $f 'affected checks and a review of the new head' && has $f 'needs? a passing run at the current head' \
    && ok "$f says what follows a failed whole-suite run: look first, the same head may run again, the finish needs a pass at the current head" || no "$f does not say what follows a failed whole-suite run"
done
bad=$(grep -rliE 'never run a failed head|failed head is not run again' skills docs || true)
[ -z "$bad" ] && ok "no text of the flow forbids a second whole run of a failed head" || no "a second whole run of a failed head is forbidden in: $bad"
# --approved holds the owner's own words, never the verdict, and the owner is asked only where the finish says so
bad=$(grep -rlE 'audited `--approved`' skills docs || true)
has $FL 'never put it in `--approved`' && has $FL '`finish-needs-review`: get the review. Ask the owner only at `finish-needs-words`' && [ -z "$bad" ] \
  && ok "the advisor's verdict never goes into --approved, and the owner is asked only at finish-needs-words" || no "the place of the advisor's verdict: $bad"
! has $FL 'spawn it on that file' && ! has $FS 'spawn it on that file' && ok "the advisor is not spawned on a bare file" || no "qargi-flow still spawns the advisor on a file with no run"
# a reviewer's DONE is the check with --lead (a revise verdict is a good report, exit 1 without it), and a verdict is never changed to pass a check
for f in contract/read-only.md skills/qargi-task/SKILL.md; do
  has $f 'qargi review check \.\./out --lead' && has $f 'revise' && ok "$f gives a reviewer's DONE as qargi review check ../out --lead and a revise verdict as a good report" || no "$f does not give the reviewer's DONE with --lead"
done
# the review role names no fixed DONE: its DONE is the DONE line of the task block, which the lead sets
has roles/review/ROLE.md 'DONE is the DONE line of your task block, not a fixed command' && has roles/review/ROLE.md 'revise. verdict is a good report' \
  && ok "roles/review/ROLE.md takes DONE from the task block and calls a revise verdict a good report" || no "roles/review/ROLE.md names a fixed DONE"
has contract/read-only.md 'never changed to make a check pass' && has roles/review/ROLE.md 'never change a verdict to make the check pass' && ok "the contract and the review role say a verdict is never changed to make a check pass" || no "no rule against changing a verdict to pass the check"

# P7: a local member has no reference store: the roles name it only under a MEMORY section; the five steps are the contract's
for r in build write; do
  has roles/$r/ROLE.md "MEMORY section or a store is mounted, read the store's .roles/$r/INDEX.md" && ok "roles/$r/ROLE.md names the reference store only when there is a MEMORY section or a mounted store" || no "roles/$r/ROLE.md names the reference store unconditionally"
done
has $C 'Without a MEMORY section or a mounted store the task block, the contract and the repository are all your instructions' && ok "the contract says what a member without a store follows" || no "the contract's sentence for a member without a store"
steps=$(awk '/^# Order of work/{f=1;next} /^# /{f=0} f && /^[1-6]\. /{printf "%s ", tolower($2)}' $W)
[ "$steps" = "orient: baseline: for run report " ] && ok "the contract orders orientation, baseline, each change, final DONE and report" || no "the contract's order of work: '$steps'"
! grep -q 'Orient\.' provision/role-seeds/build/reference/workflow/workflow.md && ok "the build seed's workflow does not repeat the lifecycle" || no "the build seed repeats the lifecycle"

# P8: commit boundaries follow concrete dependencies and keep their supporting material together
if python3 -I - <<'PY'
from pathlib import Path

contract = Path("contract/write.md").read_text()
rule = next(line for line in contract.splitlines() if line.startswith("- A role that commits makes"))
changelog = Path("packs/skills/keep-a-changelog/SKILL.md").read_text()
when = changelog.split("## When\n", 1)[1].split("\n## ", 1)[0]
review = Path("packs/skills/review-findings/SKILL.md").read_text()
contributing = Path("CONTRIBUTING.md").read_text()
guide = " ".join(contributing.split("## Changes\n", 1)[1].split("\n## ", 1)[0].split())
for text in (rule, when, review):
    for term in ("concrete changes and dependencies", "buildable", "directory counts", "patch size", "advisory prompts"):
        assert term in text, (term, text)
for text in (rule, when, review, guide):
    for delayed in ("three or more", "in the next", "then docs and changelog"):
        assert delayed not in text, (delayed, text)
assert "same commit as the change" in guide
assert "one logical change with its supporting tests, docs and changelog entry" in guide
assert "builds and passes independently" in guide
assert "Concrete changes and dependencies determine commit boundaries" in guide
assert "Directory counts and patch size prompt substantive cohesion review" in guide
assert "one logical change per commit with its tests" in rule
assert "Keep its supporting docs and changelog entry in that commit" in rule
assert "same commit as the change" in when and "with its tests and docs" in when
assert "Never add the entry later as a separate fix-up commit" in when
assert "supporting tests, documentation and changelog" in review
assert "one patch per actual commit" in review
assert "Reject semantically mixed work with evidence naming independent changes or broken dependencies" in review
assert "Source acceptance requires independent inspection" in review
PY
then ok "commit policy keeps supporting material together and uses evidence for cohesive buildable boundaries"
else no "commit policy must keep supporting material together and use evidence for cohesive buildable boundaries"; fi

exit $fail
