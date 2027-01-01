# Refusals

Generated from `lib/refusals.json` by `python3 lib/refusal.py page`; edit the catalogue, not this page. A refusal is a rule that
stopped a verb. The catalogue names each rule once, with the reason it exists, so that a lead or a member can read the rule before a
verb refuses it.

## What a refusal prints

On standard error, the contract line first, then the human lines:

```
qargi-refusal/1 {"code":"plan-stale","exit":1,"verb":"release push","project":"acme","role":null,"epoch":null,"state":null,"tx":null,"detail":"moved=head","schema":1,"kind":"qargi-refusal"}
qargi: refused [plan-stale] ...
  why: ...
  next: ...
```

`detail` is qargi's own text: the typed fields as `key=value`. A value that a lead chose (a ref, a path or a name) appears in the human
lines only; in `detail` it is a digest of 12 hex digits. A list prints three items and `+N`. The line stays under 4 KiB. The object names
its document with `schema` (an integer, 1; equal to the number in the prefix) and `kind` (`qargi-refusal`), its last two keys; a new field
after them keeps the integer. `exit` is the exit status of the process: 1 for a refusal, 2 for a guard's deny, a verb that does not
apply, an owner signature asked outside the owner's own session (the class `owner-context`) or a PATH that reaches the files of a task (the class `path-lookup`), 3 for a remote of the shared records that
could not be asked (the class `marshal-remote`), for a push request whose remote the relay could not ask (the class `seat-push`)
and for a local run that finds no native program to start for a runtime's command (the class `runtime-lookup`),
77 for a refusal of the lead seat. `notice`
prints `qargi: note [code] ...` and a `next:` line, with no contract line, and exits 0: the verb did its work and names a rule that
will apply later.

## What moved: the basis of a plan

`plan_token --basis "LABELS" --verb VERB --target PROJECT:OBJECT` in a plan hashes its input as `plan_token` always has (a token is the same with or without the basis) and
keeps the plan in `STATE/plans/TOKEN.json` (mode 600, seven days) as the record `qargi.plan/0`, which `qargi plan show TOKEN` prints. LABELS are words separated by spaces,
each `label` or `label:kind` (`ref`, `path`, `name`, `sha`, `label` or `count`; a label with no kind is `name`): line N of the plan is
labelled with word N, and the lines after the last word belong to it. When `--plan` names a token that is no longer the plan's,
`plan-stale` says which labels differ between the plan that was shown and the plan now (`moved`), or `unrecorded` when either plan was
planned without a basis. Nothing is kept in a dry run.

## Statuses

- `live`: a verb of this build raises the code (or, for the `verify.environment` codes and the guard's, prints it at the sites the catalogue lists).
- `planned`: written down so that it is reviewed early; no verb raises it yet.
- `withdrawn`: no longer raised; the code is never reused.

No code of this catalogue starts with `pack-`: the lint refuses it, because the codes a provider pack prints are `[pack-...]` and stay apart from qargi's own.

The codes of the classes `seat-gate` and `seat-door` are the lists of R52 and R70 of the [lead seat contract](lead-seat.md); the lint
compares them with that page.

## Codes

| Code | Class | Exit | Status | Rule |
| --- | --- | --- | --- | --- |
| [`import-url-form`](#import-url-form) | acquisition | 1 | live | An origin is an https URL with no user, query or fragment on a public host, with a ref and a commit of the strict forms |
| [`import-path-form`](#import-path-form) | acquisition | 1 | live | The path of a pack in its source is relative and stays inside the source |
| [`import-tree-entry`](#import-tree-entry) | acquisition | 1 | live | A source holds only regular files and directories |
| [`import-too-large`](#import-too-large) | acquisition | 1 | live | A source stays within the limits of a pack |
| [`always-ask`](#always-ask) | approval | 1 | live | A verb of the owner's rule always_ask runs only with the owner's words |
| [`approval-missing`](#approval-missing) | approval | 1 | live | An apply that the owner must approve is given the owner's own words with --approved |
| [`approval-inside-run`](#approval-inside-run) | approval | 1 | planned | A member run, or a verb called inside an approved apply, never gives --approved |
| [`finish-needs-review`](#finish-needs-review) | approval | 1 | live | feature finish needs a sign-off of exactly the head it merges, or the owner's words for a finish without a review |
| [`finish-needs-words`](#finish-needs-words) | approval | 1 | live | feature finish goes without the owner's words only when all of its conditions hold |
| [`upgrade-needs-words`](#upgrade-needs-words) | approval | 1 | live | An upgrade goes without the owner's words only when all of its conditions hold |
| [`upgrade-rules-unread`](#upgrade-rules-unread) | approval | 1 | live | While the owner's rules are not understood as a whole, qargi is upgraded only to a signed tag |
| [`upgrade-unsigned`](#upgrade-unsigned) | approval | 1 | live | With the owner's rule upgrade_signed set to required, qargi is upgraded only to a signed tag |
| [`capability-unknown`](#capability-unknown) | capability | 1 | live | A capability verb names a capability that the records of its project hold |
| [`capability-state`](#capability-state) | capability | 1 | live | A capability verb runs only in the states it applies to |
| [`capability-action`](#capability-action) | capability | 1 | live | A capability decision takes an action its candidate allows, and a brief follows a decision to author |
| [`capability-not-met`](#capability-not-met) | capability | 1 | live | A capability is satisfied only when the pack is linked and eligible on every target |
| [`checkout-tracked-conflict`](#checkout-tracked-conflict) | checkout | 1 | live | qargi writes a file of its own into a checkout only where the repository tracks nothing |
| [`cut-not-covering`](#cut-not-covering) | cut | 1 | live | The approval of a release cut covers only the steps its plan listed, while what the cut fixed still holds |
| [`cut-lead-changed`](#cut-lead-changed) | cut | 1 | live | A release cut belongs to the lead that approved it |
| [`cut-branch-moved`](#cut-branch-moved) | cut | 1 | live | A release cut stands only while its branch is where the cut left it |
| [`cut-fix-outside`](#cut-fix-outside) | cut | 1 | live | A fix recorded on a release branch goes on under the cut's approval only when it stays inside the paths the cut named |
| [`draft-run-unverified`](#draft-run-unverified) | draft | 1 | live | A run draft is taken from a run the lead verified and applied, at the tip its apply recorded |
| [`draft-live-source`](#draft-live-source) | draft | 1 | live | A member's draft is imported only from its verified run, never by an ordinary import of its files |
| [`draft-binding`](#draft-binding) | draft | 1 | live | A tool draft carries no vault binding |
| [`draft-write-ok`](#draft-write-ok) | draft | 1 | live | A tool draft does not say write_ok |
| [`draft-policy`](#draft-policy) | draft | 1 | live | Every policy of a tool draft is always_ask |
| [`draft-not-mergeable`](#draft-not-mergeable) | draft | 1 | live | A branch that adds a path under .qargi-drafts/ is not merged |
| [`feature-runs-open`](#feature-runs-open) | feature | 1 | live | A feature is finished when none of its runs is open |
| [`join-too-many`](#join-too-many) | feature | 1 | live | A join feature holds two features at most |
| [`join-member-moved`](#join-member-moved) | feature | 1 | live | A join is finished only while the head of each member feature is inside it |
| [`join-other-feature`](#join-other-feature) | feature | 1 | live | A join holds the work of its members and of no other feature, and no member is a join itself |
| [`signoff-behind-develop`](#signoff-behind-develop) | feature | 1 | live | A feature is reviewed when it holds develop |
| [`signoff-revised`](#signoff-revised) | feature | 1 | live | A review that says revise stands for its head |
| [`signoff-disputed`](#signoff-disputed) | feature | 1 | live | An accept does not outweigh a review of the same head that says revise or may say it |
| [`signoff-history-damaged`](#signoff-history-damaged) | feature | 1 | live | A sign-off counts only beside a history that can be read whole |
| [`signoff-not-taken`](#signoff-not-taken) | feature | 1 | live | A sign-off is written only for a whole review of exactly this head |
| [`feature-merge-unverified`](#feature-merge-unverified) | feature | 1 | live | A task branch is merged into a feature only when each of its runs passed local verify |
| [`task-check-missing`](#task-check-missing) | feature | 1 | live | The work of a task is merged only after its task check passed on it |
| [`task-check-failed`](#task-check-failed) | feature | 1 | live | The work of a task whose check failed is not merged |
| [`task-check-kept`](#task-check-kept) | feature | 1 | live | A task check that failed is not replaced by another one for the same content |
| [`review-merge-behind`](#review-merge-behind) | feature | 1 | live | A task is merged into the one branch of a plain project only while that branch stands where the checked work begins |
| [`merge-tree-unexpected`](#merge-tree-unexpected) | feature | 1 | live | A merge given --expect-tree moves a ref only when the merge has that tree |
| [`finish-tree-unverified`](#finish-tree-unverified) | feature | 1 | live | feature finish moves develop only to a merge whose tree is the tree the whole suite passed on |
| [`finish-suite-unproven`](#finish-suite-unproven) | feature | 1 | live | feature finish takes its steps only on one whole-suite record that is a pass at the feature head it merges |
| [`finish-develop-behind-origin`](#finish-develop-behind-origin) | feature | 1 | live | feature finish merges into develop only when develop holds what origin/develop holds |
| [`finish-head-replaced`](#finish-head-replaced) | feature | 1 | live | feature finish takes its steps only for a feature head that has no replace ref |
| [`finish-graft-file`](#finish-graft-file) | feature | 1 | live | feature finish takes its steps only in a repository that has no graft file |
| [`finish-secret-scan`](#finish-secret-scan) | feature | 1 | live | feature finish and release finish push or move a branch only when the secret scan of exactly the commits they put on it passes |
| [`finish-trailer-rejected`](#finish-trailer-rejected) | feature | 1 | live | With review.trailer_policy reject, a commit that carries a refused attribution line does not reach a long-lived branch through a finish |
| [`push-secret-scan`](#push-secret-scan) | feature | 1 | live | a verb that pushes commits to origin outside a finish (release push and release fix --push, release site, and feature start, merge and sync under branches.push_features) or writes a request for such a push (push-request feature and develop) goes on only when the secret scan of what the push sends passes |
| [`verify-tree-unknown`](#verify-tree-unknown) | feature | 1 | live | feature verify, release verify and suite run --at run their command and record its result (a record of the branch, a line of the history) only on a checkout whose tree they established |
| [`verify-not-finishable`](#verify-not-finishable) | feature | 1 | live | feature verify starts a whole-suite run only on a head that feature finish would take today, apart from what the run itself decides, unless the run is a deliberate checkpoint (--checkpoint) |
| [`remote-verify-unreachable`](#remote-verify-unreachable) | feature | 1 | live | feature verify --on DEST goes on only with an answer of qargi suite serve on the other host |
| [`remote-verify-refused`](#remote-verify-refused) | feature | 1 | live | feature verify --on DEST takes no result from a host that refused the request |
| [`remote-verify-host-unknown`](#remote-verify-host-unknown) | feature | 1 | live | A whole-suite run is asked only of a host whose answer names a key the owner accepted; that it holds the key shows in the signature of the result |
| [`remote-verify-differs`](#remote-verify-differs) | feature | 1 | live | A whole-suite run on another host counts only when that host has the same project, test command, verify.environment, qargi and doctor lines as this one |
| [`remote-verify-no-reference`](#remote-verify-no-reference) | feature | 1 | live | A pass from another host is taken only when this host knows, from a whole-suite pass of its own on develop, which lines it leaves out itself |
| [`remote-verify-skips`](#remote-verify-skips) | feature | 1 | live | A pass from another host counts only when it left out nothing that this host runs, and says so in a complete list |
| [`remote-verdict-invalid`](#remote-verdict-invalid) | feature | 1 | live | A result from another host is taken only when it is the signed result of exactly the commit, tree, command and verify.environment that this host asked for |
| [`finish-remote-unproven`](#finish-remote-unproven) | feature | 1 | live | feature finish takes a pass from another host only while its record says what was signed there and the owner still accepts the key |
| [`push-request-unset`](#push-request-unset) | feature | 1 | live | a push request needs the project answer push_request, with mailbox, project and role |
| [`push-request-shape`](#push-request-shape) | feature | 1 | live | a push request is written only for commits that the program outside takes by the form |
| [`push-request-no-finish`](#push-request-no-finish) | feature | 1 | live | a push of develop is requested only for a merge that feature finish put on the ref of the merges on their way |
| [`push-request-final`](#push-request-final) | feature | 1 | live | a commit whose answer cannot change is not requested again |
| [`push-request-suite`](#push-request-suite) | feature | 1 | live | a push request needs the whole-suite result that feature finish needs |
| [`push-request-open`](#push-request-open) | feature | 1 | live | one push request is open at a time |
| [`push-request-unclear`](#push-request-unclear) | feature | 1 | live | after an unclear answer nothing is sent, of whatever branch, before a person has looked |
| [`push-request-branch`](#push-request-branch) | feature | 1 | live | the request branch holds requests only and is never checked out |
| [`push-request-mailbox`](#push-request-mailbox) | feature | 1 | live | a push request is sent only when the answers can be read |
| [`push-request-record`](#push-request-record) | feature | 1 | live | a kept push request is sent again byte for byte |
| [`push-request-none`](#push-request-none) | feature | 1 | live | qargi push-request answer and looked are about a request that was made here |
| [`finish-request-record`](#finish-request-record) | feature | 1 | live | a finish that waits for origin is gone on with from its record, or not at all |
| [`finish-request-base`](#finish-request-base) | feature | 1 | live | a finish for a push request starts from the commit that origin's develop is known to have |
| [`finish-request-setting`](#finish-request-setting) | feature | 1 | live | no other project setting contradicts push_request |
| [`develop-next-busy`](#develop-next-busy) | feature | 1 | live | one merge into develop waits for origin at a time |
| [`develop-next-unknown`](#develop-next-unknown) | feature | 1 | live | only feature finish moves the branch where a merge waits for origin |
| [`develop-next-moved`](#develop-next-moved) | feature | 1 | live | develop here goes forward to the merge that origin took, and is never reset |
| [`finish-request-waits`](#finish-request-waits) | feature | 1 | live | while a finish waits for origin, its record stays where it is, under a version that can read it |
| [`develop-run-failed`](#develop-run-failed) | feature | 1 | live | while the run of a merge that origin holds has failed, only the feature that mends develop is finished |
| [`ro-write-outside`](#ro-write-outside) | guard | 2 | live | A read-only run writes only OUT and TMP |
| [`ro-second-tree`](#ro-second-tree) | guard | 2 | live | A read-only run makes no second tree of the clone inside the clone |
| [`ro-env-restricted`](#ro-env-restricted) | guard | 2 | live | A read-only run does not assign the variables that decide what runs |
| [`member-push`](#member-push) | guard | 2 | live | A member never pushes |
| [`member-lead-verb`](#member-lead-verb) | guard | 2 | live | A member does not run the lead's verbs |
| [`member-run-record`](#member-run-record) | guard | 2 | live | A member does not write the lead's run records |
| [`member-box-envelope`](#member-box-envelope) | guard | 2 | live | Under the member sandbox a member's shell command runs only inside its envelope |
| [`member-box-run`](#member-box-run) | guard | 2 | live | A member works only in an open run of its own project and role |
| [`member-box-path`](#member-box-path) | guard | 2 | live | Under the member sandbox a file tool reaches only what the box of the member's run shows |
| [`member-hook-stale`](#member-hook-stale) | guard | 2 | live | A member's hook command names its project and roles |
| [`member-run-owner`](#member-run-owner) | guard | 2 | live | One agent works in one run, and one run has one agent |
| [`member-run-owner-record`](#member-run-owner-record) | guard | 2 | live | The record of the agents and their runs is readable and writable, and by its owner alone |
| [`member-agent-id`](#member-agent-id) | guard | 2 | live | The hook's input names the agent that makes the call |
| [`member-managed`](#member-managed) | guard | 2 | live | Under a managed hook every call is tied to one registered member, or refused |
| [`member-managed-shared`](#member-managed-shared) | guard | 2 | live | Under a managed hook the directory of the session belongs to one project |
| [`member-managed-record`](#member-managed-record) | guard | 2 | live | Under a managed hook the records that say what a member may do are readable and valid |
| [`member-managed-hook`](#member-managed-hook) | guard | 2 | live | A managed hook hands over what the guard finds the member by |
| [`member-managed-variable`](#member-managed-variable) | guard | 2 | live | Under a managed hook a command outside the envelope expands no variable the hook does not see |
| [`lead-state-member-run`](#lead-state-member-run) | lead-state | 1 | live | The lead's state is exported and imported by the lead, never in a member's run |
| [`lead-state-out-invalid`](#lead-state-out-invalid) | lead-state | 1 | live | A bundle of the lead's state is written only into a new or empty directory outside every repository and the qargi directories |
| [`lead-state-unportable`](#lead-state-unportable) | lead-state | 1 | live | The answers a bundle carries name no absolute path outside QARGI_HOME, the repository and the work tree |
| [`lead-state-manifest-invalid`](#lead-state-manifest-invalid) | lead-state | 1 | live | An import reads a bundle only through a manifest that is a valid document of the kind qargi-lead-state |
| [`lead-state-project-mismatch`](#lead-state-project-mismatch) | lead-state | 1 | live | A bundle is imported only into a repository of the project it was exported from |
| [`lead-state-digest-mismatch`](#lead-state-digest-mismatch) | lead-state | 1 | live | Every file of a bundle has the length and the sha256 its manifest says |
| [`lead-state-entry-refused`](#lead-state-entry-refused) | lead-state | 1 | live | An import takes in only the regular files its manifest lists, each at a place of the closed list of its class, never through a link |
| [`lead-state-conflict`](#lead-state-conflict) | lead-state | 1 | live | An import never writes over what this seat holds: it moves a ref only forward, never under a work tree that has it checked out and never to a commit unrelated to the remote-tracking branch of its name, and it keeps the answers' repo.path |
| [`lead-state-secret`](#lead-state-secret) | lead-state | 1 | live | A bundle of the lead's state holds no secret: the secret scan of its files passes before it is written |
| [`lead-state-bundle-invalid`](#lead-state-bundle-invalid) | lead-state | 1 | live | repo.bundle is verified by git, holds exactly the refs the manifest names, and every ref's commit is in the repository before a ref is made |
| [`lead-state-library-refused`](#lead-state-library-refused) | lead-state | 1 | live | An import takes a bundle's pack library only as qargi import takes an archive's: every pack name unique across the kinds, every pack record and the acceptances readable, the library locked at one published generation |
| [`origin-none`](#origin-none) | library | 1 | live | An update or an origin check needs a pack whose origin can be fetched again |
| [`origin-unconfirmed`](#origin-unconfirmed) | library | 1 | live | The origin of a pack is contacted only once the owner confirmed it |
| [`origin-unreachable`](#origin-unreachable) | library | 1 | live | An origin that does not answer changes nothing and is reported as not known |
| [`library-drift`](#library-drift) | library | 1 | live | A pack is updated or delivered only while its content is the content that was approved |
| [`library-local-fork`](#library-local-fork) | library | 1 | live | An update replaces the local changes of a pack only when told to |
| [`library-unapproved`](#library-unapproved) | library | 1 | live | Every delivery of a pack needs a present approval that matches its content |
| [`marshal-feature-unknown`](#marshal-feature-unknown) | marshal | 1 | live | A feature the marshal is asked about exists |
| [`marshal-feature-held`](#marshal-feature-held) | marshal | 1 | live | A feature another live lead holds is not changed or taken |
| [`marshal-handoff-file`](#marshal-handoff-file) | marshal | 1 | live | A handoff note is written only to a new file outside every repository and the qargi directories, and never by a member |
| [`marshal-refused`](#marshal-refused) | marshal | 1 | live | The marshal answers a call only when its own conditions hold |
| [`marshal-instance-invalid`](#marshal-instance-invalid) | marshal | 1 | live | The instance id of this machine is well formed |
| [`marshal-instance-moved`](#marshal-instance-moved) | marshal | 1 | live | The instance id of a qargi state belongs to the machine and OS user that made it |
| [`marshal-switch-old`](#marshal-switch-old) | marshal | 1 | live | A marshal switch is of the shape this release reads |
| [`marshal-remote-absent`](#marshal-remote-absent) | marshal | 1 | live | The remote that keeps the shared marshal records exists in the repository |
| [`marshal-key-old`](#marshal-key-old) | marshal | 1 | live | The marshal's signing key names a principal that is not the one of 0.3.10 |
| [`marshal-remote-unfetched`](#marshal-remote-unfetched) | marshal | 1 | live | A verb that fetches nothing answers only from records this machine has fetched from the switch's remote |
| [`marshal-remote-unreachable`](#marshal-remote-unreachable) | marshal-remote | 3 | live | A verb that needs the answer of the shared records does not go on from a cache without being told to |
| [`methodology-no-flow`](#methodology-no-flow) | methodology | 2 | live | A verb of the git-flow shape runs only on a project whose methodology has that flow |
| [`prefs-terminal`](#prefs-terminal) | owner-context | 2 | live | A rule that makes qargi ask less is stored at the owner's own terminal |
| [`sign-context`](#sign-context) | owner-context | 2 | live | The owner signs at their own terminal, never in a member run, a nested call or a coordinator session |
| [`signers-missing`](#signers-missing) | owner-signature | 1 | live | The owner signers file exists at one of its two fixed places |
| [`signers-unsafe`](#signers-unsafe) | owner-signature | 1 | live | The owner signers file and every directory above it are owned by root or this user and cannot be written by group or others |
| [`signers-grammar`](#signers-grammar) | owner-signature | 1 | live | Every line of the owner signers file follows the grammar of the file |
| [`signers-not-distinct`](#signers-not-distinct) | owner-signature | 1 | live | An owner key is never also a key of an automated signer |
| [`sig-armor`](#sig-armor) | owner-signature | 1 | live | A signature is ASCII text with LF line ends, in a fixed size, in the armour of an SSH signature |
| [`sig-malformed`](#sig-malformed) | owner-signature | 1 | live | A signature is exactly the SSHSIG wire format and uses the whole of its bytes |
| [`sig-kind`](#sig-kind) | owner-signature | 1 | live | An owner signature is made by a key of an owner type |
| [`sig-mismatch`](#sig-mismatch) | owner-signature | 1 | live | The algorithm of a signature is the type of its key |
| [`sig-namespace`](#sig-namespace) | owner-signature | 1 | live | A signature is made in the namespace the check asks for, and the key is listed for it |
| [`sig-reserved`](#sig-reserved) | owner-signature | 1 | live | The namespace git is used only for signed tag and commit objects |
| [`sig-type`](#sig-type) | owner-signature | 1 | live | A key type signs only the namespaces whose row admits it |
| [`sig-principal`](#sig-principal) | owner-signature | 1 | live | The owner signers file lists a key for the project's owner principal |
| [`sig-key`](#sig-key) | owner-signature | 1 | live | The key of a signature is listed for the principal and the namespace |
| [`sig-expired`](#sig-expired) | owner-signature | 1 | live | The line of the key in the owner signers file has not passed its valid-before date |
| [`sig-application`](#sig-application) | owner-signature | 1 | live | A security key's application is the one the project's owner answer names |
| [`sig-invalid`](#sig-invalid) | owner-signature | 1 | live | ssh-keygen verifies the signature against the same signers at the same time |
| [`sig-tool-key`](#sig-tool-key) | owner-signature | 1 | live | The key ssh-keygen names as the one it verified with is the key the signature carries |
| [`sig-flags`](#sig-flags) | owner-signature | 1 | live | A security key's signature reports the touch and the PIN its namespace needs |
| [`sign-request-none`](#sign-request-none) | owner-signature | 1 | live | A signature is taken in only for an open request that qargi wrote |
| [`sign-request-expired`](#sign-request-expired) | owner-signature | 1 | live | A signature request is open for 72 hours |
| [`sign-request-stale`](#sign-request-stale) | owner-signature | 1 | live | A signature is taken in only when nothing moved since the request |
| [`sign-request-mismatch`](#sign-request-mismatch) | owner-signature | 1 | live | The payload rebuilt from the record is the payload that was requested |
| [`sign-request-used`](#sign-request-used) | owner-signature | 1 | live | A request is used once |
| [`sign-on-host-off`](#sign-on-host-off) | owner-signature | 1 | live | A project whose owner.signing is request signs only on the owner's signing machine |
| [`keygen-missing`](#keygen-missing) | owner-signature | 1 | live | A system ssh-keygen exists at one of its fixed paths |
| [`keygen-unsafe`](#keygen-unsafe) | owner-signature | 1 | live | The system ssh-keygen and every directory to it are owned by root and cannot be written by group or others |
| [`git-missing`](#git-missing) | owner-signature | 1 | live | A system git exists at one of its fixed paths |
| [`git-unsafe`](#git-unsafe) | owner-signature | 1 | live | The system git and every directory to it are owned by root and cannot be written by group or others |
| [`sign-checkout`](#sign-checkout) | owner-signature | 1 | live | Owner signing runs only from the installed tool |
| [`sign-terminal`](#sign-terminal) | owner-signature | 1 | live | Owner signing has a terminal on standard input |
| [`sign-payload`](#sign-payload) | owner-signature | 1 | live | Owner signing shows what it signs, from the bytes, and signs only a payload it can describe |
| [`sign-failed`](#sign-failed) | owner-signature | 1 | live | ssh-keygen signs, in time, and writes one regular file |
| [`owner-key`](#owner-key) | owner-signature | 1 | live | The key file is an OpenSSH private key of an owner type, listed live for the owner |
| [`owner-key-unprotected`](#owner-key-unprotected) | owner-signature | 1 | live | A software owner key is passphrase-encrypted, mode 0600 and outside every repository and qargi directory |
| [`object-read`](#object-read) | owner-signature | 1 | live | Git reads the object, in time and within bounds |
| [`object-id`](#object-id) | owner-signature | 1 | live | The object id is a full id, and the bytes read hash to it |
| [`object-grafts`](#object-grafts) | owner-signature | 1 | live | The repository has no grafts file that rewrites its history |
| [`object-type`](#object-type) | owner-signature | 1 | live | A release tag is an annotated tag object, and the bootstrap is a commit |
| [`object-shape`](#object-shape) | owner-signature | 1 | live | A tag object has the header qargi expects, in that order |
| [`object-target`](#object-target) | owner-signature | 1 | live | The tag is of type commit and names the commit it was asked for |
| [`object-tag-name`](#object-tag-name) | owner-signature | 1 | live | The tag is named as the release |
| [`object-sig`](#object-sig) | owner-signature | 1 | live | A signed Git object holds exactly one SSH signature, the last bytes of the object |
| [`object-trust`](#object-trust) | owner-signature | 1 | live | The signers, the principal, the application, the key tool and git lie outside the repository being verified |
| [`skill-meta-invalid`](#skill-meta-invalid) | packs | 1 | live | The front matter of a skill is the portable subset that the one strict reader reads |
| [`skill-md-nested`](#skill-md-nested) | packs | 1 | live | A skill pack holds one SKILL.md, the one at its top folder |
| [`medium-invalid`](#medium-invalid) | packs | 1 | live | A medium pack is the format its one validator reads, and nothing more |
| [`generator-invalid`](#generator-invalid) | packs | 1 | live | A generator pack is the format its one validator reads, and nothing more |
| [`medium-unapproved`](#medium-unapproved) | packs | 1 | live | A medium's checks run only from content its approval covers |
| [`medium-member-exec`](#medium-member-exec) | packs | 1 | live | A member's run checks no medium that declares an executable check |
| [`medium-judge-answer`](#medium-judge-answer) | packs | 1 | live | A judge's answer is one JSON document of the closed schema, quoting only its items |
| [`medium-egress`](#medium-egress) | packs | 1 | live | A judge receives only the fields the medium lets reach a hosted judge |
| [`medium-unknown`](#medium-unknown) | packs | 1 | live | A task names a medium that is in the lead's library |
| [`medium-role`](#medium-role) | packs | 1 | live | A medium is produced only by the roles its pack names |
| [`medium-mode`](#medium-mode) | packs | 1 | live | A task takes a medium only by a mode this build has |
| [`tool-unlisted-unattended`](#tool-unlisted-unattended) | packs | 1 | live | A tool of a pack the owner did not create has a recorded listing before its policy is always_allow or auto |
| [`task-check-path`](#task-check-path) | path-lookup | 2 | live | A task check is run with a PATH that names no directory of the task |
| [`plan-missing`](#plan-missing) | plan | 1 | live | A token covers the plan the person saw |
| [`plan-stale`](#plan-stale) | plan | 1 | live | A token covers the plan the person saw |
| [`plan-unknown`](#plan-unknown) | plan | 1 | live | qargi plan show answers for a plan that this build kept a record of |
| [`plan-expired`](#plan-expired) | plan | 1 | live | A stored plan is shown for the seven days it is kept |
| [`plan-record-invalid`](#plan-record-invalid) | plan | 1 | live | A stored plan is shown only when its file is whole |
| [`project-remove-unknown`](#project-remove-unknown) | project-remove | 2 | live | qargi project remove, set, unset and id name a project with stored answers |
| [`project-remove-feature`](#project-remove-feature) | project-remove | 2 | live | A project with an open feature is not removed |
| [`project-remove-run`](#project-remove-run) | project-remove | 2 | live | A project with an open run is not removed |
| [`project-remove-lease`](#project-remove-lease) | project-remove | 2 | live | A project with a live marshal lease is not removed |
| [`project-remove-release`](#project-remove-release) | project-remove | 2 | live | A project with an open release cut is not removed |
| [`project-remove-linked`](#project-remove-linked) | project-remove | 2 | live | A project whose work tree is linked is not removed |
| [`project-remove-cloud`](#project-remove-cloud) | project-remove | 2 | live | A project bound to a cloud workspace is not removed |
| [`project-remove-instances`](#project-remove-instances) | project-remove | 2 | live | A project with registered instances is not removed |
| [`project-remove-unreadable`](#project-remove-unreadable) | project-remove | 2 | live | A project is not removed while something that could hold it back cannot be read |
| [`render-answer-unapproved`](#render-answer-unapproved) | project-rule | 1 | live | A change of render.owner or render.broker takes a plan token and the owner's words |
| [`project-id-change`](#project-id-change) | project-rule | 1 | live | The id of a project is made once by qargi and no verb changes it |
| [`project-id-taken`](#project-id-taken) | project-rule | 1 | live | No two projects of one machine hold the same id |
| [`runtime-unusable`](#runtime-unusable) | project-rule | 1 | live | An extra runtime is sealed, local, started by a command, and not the project's own |
| [`runtime-reads-unacknowledged`](#runtime-reads-unacknowledged) | project-rule | 1 | live | The owner's approval of a runtime that does not confine reads says so |
| [`runtime-option-unacknowledged`](#runtime-option-unacknowledged) | project-rule | 1 | live | The owner's approval of a run option says what it opens |
| [`runtime-option-class`](#runtime-option-class) | project-rule | 1 | live | A run option is for the run classes its definition names |
| [`runtime-barrier-missing`](#runtime-barrier-missing) | project-rule | 1 | live | A read-only role needs the barrier of its own runtime; the acceptance of the project's own runtime does not count |
| [`runtime-not-enabled`](#runtime-not-enabled) | project-rule | 1 | live | A run uses a runtime the project enabled |
| [`runtime-profile-model`](#runtime-profile-model) | project-rule | 1 | live | A profile's model belongs to the runtime the profile is resolved in |
| [`runtime-hidden-path`](#runtime-hidden-path) | project-rule | 1 | planned | A member sees its clone, contract and OUT |
| [`member-skills-name-collision`](#member-skills-name-collision) | project-rule | 1 | live | A run's managed member skills share no name with a skill its checkout commits |
| [`owner-answer-unapproved`](#owner-answer-unapproved) | project-rule | 1 | live | A change of an owner answer takes a plan token and the owner's words |
| [`repo-path-unapproved`](#repo-path-unapproved) | project-rule | 1 | live | A change of the repository of a project whose rules ask more takes a plan token and the owner's words |
| [`push-answer-unapproved`](#push-answer-unapproved) | project-rule | 1 | live | A widening of a push answer takes a plan token and the owner's words |
| [`check-answer-unapproved`](#check-answer-unapproved) | project-rule | 1 | live | Changing the checks of a project takes a plan token and the owner's words |
| [`trailer-rule-unapproved`](#trailer-rule-unapproved) | project-rule | 1 | live | Weakening the attribution rule takes a plan token and the owner's words |
| [`repo-url-sign-in`](#repo-url-sign-in) | project-rule | 1 | live | The stored address of a repository holds no sign-in |
| [`project-no-url`](#project-no-url) | project-rule | 1 | live | A verb that needs the repository's address on a host runs only on a project that has one |
| [`release-notes-empty`](#release-notes-empty) | release | 1 | live | A release has notes |
| [`release-notes-too-long`](#release-notes-too-long) | release | 1 | live | Notes the lead wrote for a release fit the page they are sent to |
| [`release-fragments-unfolded`](#release-fragments-unfolded) | release | 1 | live | A release branch holds no unfolded changelog fragment when it is pushed or finished |
| [`release-pr-identity`](#release-pr-identity) | release | 1 | live | The release branch and pull request must match the expected repository, target, head and pull request number |
| [`release-pr-checks`](#release-pr-checks) | release | 1 | live | Release finish requires passing checks for the confirmed pull request. Only checks that cannot be read, and checks that all passed on a head without a workflow, can be passed over, in the owner's words and with a recorded pass of the whole suite at the released head |
| [`push-recovery-destination`](#push-recovery-destination) | release | 1 | live | Recovery must check the destination of the attempted release push |
| [`tag-foreign`](#tag-foreign) | release | 1 | live | An owner-signed release uses only the tag object its finish signed and recorded, here and at the publication repository |
| [`push-dest-multiple`](#push-dest-multiple) | release | 1 | live | The push of an owner-signed release goes to one receiving repository |
| [`push-uncertain`](#push-uncertain) | release | 1 | live | A push of an owner-signed release whose outcome is unknown is resolved by looking at the push address, never by guessing |
| [`research-online-needed`](#research-online-needed) | research | 1 | live | A verb reaches the network only when it is given --online |
| [`research-host-not-listed`](#research-host-not-listed) | research | 1 | live | Research and discovery reach only the hosts their source lists, at every hop |
| [`research-address-refused`](#research-address-refused) | research | 1 | live | A request goes only to a public address, the one that was checked |
| [`research-budget`](#research-budget) | research | 1 | live | A research operation stays within its budget of requests, bytes and time |
| [`research-entry-mismatch`](#research-entry-mismatch) | research | 1 | live | A research report, or the registry entry a draft was written for, describes the entry being imported |
| [`research-source-unreachable`](#research-source-unreachable) | research | 1 | live | A source that does not answer leaves its sections unknown, never filled in |
| [`runtime-program-unresolved`](#runtime-program-unresolved) | runtime-lookup | 3 | live | A local run starts a native program: one named by the command on PATH, the target of a plain launcher, or the program the owner pinned |
| [`seated-project`](#seated-project) | seat-door | 1 | planned | A marshal claim, take or release is not run on a seated project (R27) |
| [`assignment-invalid`](#assignment-invalid) | seat-door | 1 | planned | An assignment is well formed and names nothing reserved or unsafe (R4, R5, R18, R19, R28, R89) |
| [`transfer-open`](#transfer-open) | seat-door | 1 | planned | A new assignment waits while a transfer is open (R43) |
| [`abort-after-fence`](#abort-after-fence) | seat-door | 1 | planned | A transfer cannot be aborted once the old lead is fenced (R42) |
| [`fence-required`](#fence-required) | seat-door | 1 | planned | A transfer goes past the fence only with an accepted fence (R36) |
| [`fence-unproven`](#fence-unproven) | seat-door | 1 | planned | A fence proves the end of this epoch (R20, R29) |
| [`readback-mismatch`](#readback-mismatch) | seat-door | 1 | planned | The read-back matches what the project says (R49) |
| [`readback-exhausted`](#readback-exhausted) | seat-door | 1 | planned | A transfer allows three failed read-backs (R39) |
| [`note-digest-mismatch`](#note-digest-mismatch) | seat-door | 1 | planned | The handoff note is the one recorded (R41, R47) |
| [`note-invalid`](#note-invalid) | seat-door | 1 | planned | The handoff note verifies and belongs to this transfer (R47) |
| [`seat-changed`](#seat-changed) | seat-door | 1 | planned | A seat write sees the seat it read (R12) |
| [`refs-backend-active`](#refs-backend-active) | seat-door | 1 | planned | The shared refs backend and a seat exclude each other (R74) |
| [`approval-refused`](#approval-refused) | seat-door | 1 | planned | A verb given --approved on a seated project is refused unless qargi host runs it (R76) |
| [`authority-store-unsafe`](#authority-store-unsafe) | seat-door | 1 | planned | The authority store and the roots are safe paths (R8, R88, R89) |
| [`content-too-large`](#content-too-large) | seat-door | 1 | planned | A record is within its limit (R18) |
| [`content-invalid`](#content-invalid) | seat-door | 1 | planned | A record other than an assignment keeps to its shape (R18, R22, R32) |
| [`symlink-refused`](#symlink-refused) | seat-door | 1 | planned | No path of the seat's stores is a symbolic link (R88) |
| [`caretaker-not-vacant`](#caretaker-not-vacant) | seat-door | 1 | planned | A caretaker order waits for a vacant seat (R75) |
| [`host-in-sandbox`](#host-in-sandbox) | seat-door | 1 | planned | qargi host runs only outside every sandbox, with a passed proof (R33, R103) |
| [`member-sandbox-off`](#member-sandbox-off) | seat-door | 1 | live | Local dispatch requires a member sandbox unless the owner accepts unboxed writes for this project and runtime |
| [`push-refused`](#push-refused) | seat-door | 1 | planned | A push that a managed lead asked for is made only when the relay's checks pass, and a refused one moves nothing local (R107) |
| [`seat-record-invalid`](#seat-record-invalid) | seat-gate | 77 | planned | The answers file of a seated project is readable and its marker valid (R54) |
| [`seat-record-missing`](#seat-record-missing) | seat-gate | 77 | planned | A seated project has its assignment file and its projection (R55) |
| [`records-disagree`](#records-disagree) | seat-gate | 77 | planned | The assignment file and the projection agree on the holder (R56) |
| [`previous-epoch`](#previous-epoch) | seat-gate | 77 | planned | The assignment file is not of an earlier epoch than the projection (R57) |
| [`projection-stale`](#projection-stale) | seat-gate | 77 | planned | The projection is as new as the assignment file (R58) |
| [`transfer-in-progress`](#transfer-in-progress) | seat-gate | 77 | planned | No lead verb changes the project while a transfer is open (R60) |
| [`readback-pending`](#readback-pending) | seat-gate | 77 | planned | No lead verb changes the project while a read-back is pending (R61) |
| [`seat-vacant`](#seat-vacant) | seat-gate | 77 | planned | A vacant seat is held by nobody who may write (R62) |
| [`not-assigned`](#not-assigned) | seat-gate | 77 | planned | A verb of class owner is not run by an assigned lead (R59) |
| [`caretaker-denied`](#caretaker-denied) | seat-gate | 77 | planned | A caretaker runs no lead verb that writes (R63) |
| [`gate-error`](#gate-error) | seat-gate | 77 | planned | A gate that cannot answer refuses (R67) |
| [`push-remote-unreachable`](#push-remote-unreachable) | seat-push | 3 | planned | A push request whose remote the relay could not ask changed nothing and may be tried again (R107) |
| [`runtime-drift`](#runtime-drift) | state | 1 | live | A run starts on the runtime it was prepared for |
| [`runtime-signin-expiring`](#runtime-signin-expiring) | state | 1 | live | A member run starts only when its private copy of the sign-in outlasts the run |
| [`runtime-program-drift`](#runtime-program-drift) | state | 1 | live | A runtime whose program the owner pinned starts only that file, as it was approved, and never falls back to PATH |
| [`lane-busy`](#lane-busy) | state | 1 | live | A member run that asked for a bounded wait starts only when the lane of its sign-in is free by then |
| [`clean-plain-resume-discard`](#clean-plain-resume-discard) | state | 1 | live | A cleanup that began as a plain clean is finished as a plain clean |
| [`widen-lead-only`](#widen-lead-only) | state | 1 | live | Only the lead widens the SCOPE of a run |
| [`widen-refused`](#widen-refused) | state | 1 | live | A widened SCOPE adds plain paths, with a reason, to a run that is not taken in yet |
| [`clean-report-patches`](#clean-report-patches) | state | 1 | live | A read-only run returns a report |
| [`clean-review-open`](#clean-review-open) | state | 1 | live | An open review of a feature is ended by feature review |
| [`clean-report-missing`](#clean-report-missing) | state | 1 | live | A read-only run needs a usable report |
| [`clean-report-invalid`](#clean-report-invalid) | state | 1 | live | The report and its paired manifest must be unambiguous |
| [`clean-manifest-missing`](#clean-manifest-missing) | state | 1 | live | A write run needs a manifest before ordinary cleanup |
| [`clean-archive-stale`](#clean-archive-stale) | state | 1 | live | What changed after its archive was made is not removed |
| [`clean-archive-failed`](#clean-archive-failed) | state | 1 | live | A discarded run is archived before it is removed |
| [`clean-output-link`](#clean-output-link) | state | 1 | live | Cleanup requires the run's own output directory |
| [`clean-saved-report`](#clean-saved-report) | state | 1 | live | A saved report survives loss of its run directory |
| [`clean-merge-repo`](#clean-merge-repo) | state | 1 | live | The merge check needs a local repository |
| [`clean-apply-unmerged`](#clean-apply-unmerged) | state | 1 | live | Cleanup requires a confirmed merge of the privately recorded apply |
| [`clean-commits-uncovered`](#clean-commits-uncovered) | state | 1 | live | The collected history must cover every local branch and HEAD |
| [`clean-commits-unknown`](#clean-commits-unknown) | state | 1 | live | Ordinary cleanup requires inspectable clone history |
| [`clean-refs-unknown`](#clean-refs-unknown) | state | 1 | live | Cleanup needs a completed observation under known ref authority |
| [`clean-diagnostics-unpublished`](#clean-diagnostics-unpublished) | state | 1 | live | Ordinary cleanup requires publication of the ref diagnostics |
| [`archive-apply-missing`](#archive-apply-missing) | state | 1 | live | Archive removal requires a completed private apply |
| [`archive-authority-changed`](#archive-authority-changed) | state | 1 | live | Only the archived legacy write run may be removed |
| [`archive-run-gone`](#archive-run-gone) | state | 1 | live | The archived run must remain present until removal |
| [`archive-refs-incomplete`](#archive-refs-incomplete) | state | 1 | live | Archive removal needs a complete ref comparison |
| [`verify-output-link`](#verify-output-link) | state | 1 | live | Verification requires the run's own output directory |
| [`verify-generation-unsaved`](#verify-generation-unsaved) | state | 1 | live | Passing verification requires a saved generation |
| [`verify-saved-report`](#verify-saved-report) | state | 1 | live | A recovered report must match the private record |
| [`verify-legacy-unsaved`](#verify-legacy-unsaved) | state | 1 | live | A legacy verification must save a consistent copy before recording success |
| [`close-verify-missing`](#close-verify-missing) | state | 1 | live | Manual close needs a passing verify of the current generation |
| [`close-output-changed`](#close-output-changed) | state | 1 | live | Manual close requires the verified output to match |
| [`close-legacy-evidence`](#close-legacy-evidence) | state | 1 | live | Legacy manual close needs matching private evidence and no apply |
| [`close-diagnostics-unpublished`](#close-diagnostics-unpublished) | state | 1 | live | Manual close requires publication of the ref diagnostics |
| [`apply-checkout-remains`](#apply-checkout-remains) | state | 1 | live | An interrupted apply checkout must be accounted for |
| [`apply-children-unknown`](#apply-children-unknown) | state | 1 | live | Recovery requires evidence that Git children have stopped |
| [`apply-invalid-branch`](#apply-invalid-branch) | state | 1 | live | An interrupted apply must name a valid branch |
| [`apply-evidence-conflict`](#apply-evidence-conflict) | state | 1 | live | Recovery must match the private apply and saved collection |
| [`apply-built-moved`](#apply-built-moved) | state | 1 | live | A built branch must still name the recorded tip |
| [`apply-retry-branch`](#apply-retry-branch) | state | 1 | live | A retry must name the interrupted branch |
| [`apply-worktrees-unknown`](#apply-worktrees-unknown) | state | 1 | live | The worktree listing must establish checkout ownership |
| [`apply-base-changed`](#apply-base-changed) | state | 1 | live | The interrupted branch must still point at its base |
| [`apply-checkout-missing`](#apply-checkout-missing) | state | 1 | live | A retry that unwinds a branch requires its own checkout |
| [`apply-checkout-unverified`](#apply-checkout-unverified) | state | 1 | live | The interrupted checkout must still hold the recorded branch at its base with a readable index |
| [`apply-index-flags`](#apply-index-flags) | state | 1 | live | The interrupted index must expose tracked changes |
| [`apply-checkout-dirty`](#apply-checkout-dirty) | state | 1 | live | Only a proven clean interrupted checkout may be removed |
| [`apply-branch-raced`](#apply-branch-raced) | state | 1 | live | The branch must still match its base at deletion |
| [`apply-branch-absence`](#apply-branch-absence) | state | 1 | live | A missing branch must have no remaining checkout registration |
| [`apply-lead-only`](#apply-lead-only) | state | 1 | live | Only the lead applies the patches of a run |
| [`apply-not-done`](#apply-not-done) | state | 1 | live | review apply applies only a series whose verified manifest says status DONE |
| [`prepare-tmp-replaced`](#prepare-tmp-replaced) | state | 1 | live | A run is recorded with the TMP that prepare made for it |
| [`prepare-no-done`](#prepare-no-done) | state | 1 | live | a run of a role that writes has a DONE from the start |
| [`task-block-changed`](#task-block-changed) | state | 1 | live | the task block of a run stays as prepare wrote it |
| [`suite-queue-busy`](#suite-queue-busy) | suite-queue | 1 | live | A whole-suite run that was given a bound on its wait for the suite queue is refused when the bound runs out |
| [`suite-check-refused`](#suite-check-refused) | suite-queue | 1 | live | qargi suite run --at runs a command only on a commit of the repository of a stored project, in the environment the official run gets |
| [`suite-host-busy`](#suite-host-busy) | suite-queue | 1 | live | With the quiet start of this host set (qargi suite quiet), a whole-suite run that has the slot starts only on a host whose load per CPU fell to the bound within the wait, and whose scratch filesystem has the free space named |
| [`suite-serve-refused`](#suite-serve-refused) | suite-serve | 1 | live | A host makes a whole-suite run for another host only for a request it can check whole: the same project, command, environment and qargi, the exact commit with its tree and refs, and a key that signs |
| [`verify-env-invalid`](#verify-env-invalid) | verify-environment | 1 | live | The verify.environment answer is a valid declaration |
| [`verify-env-change-unapproved`](#verify-env-change-unapproved) | verify-environment | 1 | live | A change of verify.environment that loosens it takes the owner's approval, and the suite runs only under the declaration qargi last accepted |
| [`verify-env-cpu-no-systemd-run`](#verify-env-cpu-no-systemd-run) | verify-environment | 1 | live | With the cpu part on, the suite runs in a scope made by systemd-run |
| [`verify-env-cpu-systemd-too-old`](#verify-env-cpu-systemd-too-old) | verify-environment | 1 | live | With the cpu part on, systemd-run is systemd 254 or newer |
| [`verify-env-cpu-no-user-manager`](#verify-env-cpu-no-user-manager) | verify-environment | 1 | live | With the cpu part on, the scope is made and the launcher reports |
| [`verify-env-cpu-readback`](#verify-env-cpu-readback) | verify-environment | 1 | live | With the cpu part on, the launcher reads back that it is alone in a new scope below qargi-verify.slice with the declared cpu.max |
| [`verify-env-signals`](#verify-env-signals) | verify-environment | 1 | live | The suite starts with default signal dispositions and an empty mask |
| [`verify-env-fds`](#verify-env-fds) | verify-environment | 1 | live | The suite starts with only the descriptors the declaration allows |
| [`verify-env-tty`](#verify-env-tty) | verify-environment | 1 | live | The suite runs in a session of its own with no terminal |
| [`verify-env-no-log`](#verify-env-no-log) | verify-environment | 1 | live | With verify.environment on, the suite's output goes to a log and never to a terminal, and the launcher's reports have a directory |
| [`verify-env-waive-unapproved`](#verify-env-waive-unapproved) | verify-environment | 1 | live | A waiver of a part stands on the plan token of a refusal of exactly those parts at this head and on the owner's words |
| [`verify-env-waive-unknown`](#verify-env-waive-unknown) | verify-environment | 1 | live | --waive-environment names parts of verify.environment that are on and can fail |
| [`verify-env-waive-used`](#verify-env-waive-used) | verify-environment | 1 | live | A waiver token is good for one run at its head |
| [`verify-env-waiver-dir`](#verify-env-waiver-dir) | verify-environment | 1 | live | A waiver is claimed in a directory of the state, with a count of the tokens used at the head, before the run starts |

## Class acquisition

### import-url-form

- Rule: An origin is an https URL with no user, query or fragment on a public host, with a ref and a commit of the strict forms.
- Why: the origin is recorded and fetched again by every update: a credential in it would be stored and printed, another scheme or a private host reaches what nobody reviewed, and a ref that starts with a dash would be read by git as an option; the form is checked before any process starts, and the URL is never printed.
- Exit 1, live.
- Fields: `verb` (verb), `part` (enum:scheme,userinfo,query,fragment,host,ref,commit).
- Message: `{verb}: the origin was refused before anything was fetched: its {part} is not of the accepted form`
- Next, for a lead: give https://HOST/PATH with no user, password, query or fragment, a ref that does not start with '-', or --commit with 40 hex digits; a source that needs a credential is not supported
- Printed at 1 site; the catalogue lists them.

### import-path-form

- Rule: The path of a pack in its source is relative and stays inside the source.
- Why: an absolute path or a `..` reads outside the source, a leading dash is taken by git as an option and a control character hides in what is printed; a run draft is read only under .qargi-drafts/ and only where the run's SCOPE allows.
- Exit 1, live.
- Fields: `verb` (verb), `problem` (enum:absolute,parent,leading-dash,control,outside-drafts,outside-scope).
- Message: `{verb}: the path in the source was refused ({problem}); nothing was read`
- Next, for a lead: give --path relative to the source, with no '..', no leading '-' and no control character (for a run draft, under .qargi-drafts/ and inside the run's SCOPE)
- Printed at 1 site; the catalogue lists them.

### import-tree-entry

- Rule: A source holds only regular files and directories.
- Why: a symbolic link, a gitlink or a special file reaches outside the pack or into another repository, and a file with a second hard link changes with a file outside the pack; the listing is judged before any content is read, as the library refuses links.
- Exit 1, live.
- Fields: `verb` (verb), `entry` (enum:symbolic-link,gitlink,other-mode,hard-link,special-file).
- Message: `{verb}: the source holds an entry that is a {entry}; nothing of it was read`
- Next, for a lead: a pack is plain files and directories: remove the entry from the source, or import a path of the source that does not hold it
- Printed at 1 site; the catalogue lists them.

### import-too-large

- Rule: A source stays within the limits of a pack.
- Why: a pack is read whole by the review and delivered to every runtime that takes it, and the limits of its file count, its size and the store fetched for it are judged from the listing before any content is read.
- Exit 1, live.
- Fields: `verb` (verb), `limit` (enum:files,bytes,store), `found` (count), `max` (count).
- Message: `{verb}: the source is over its limit of {limit} ({found}, at most {max}); nothing was read into the library`
- Next, for a lead: import a narrower path of the source with --path, or make the pack smaller
- Printed at 1 site; the catalogue lists them.

## Class approval

### always-ask

- Rule: A verb of the owner's rule always_ask runs only with the owner's words.
- Why: the owner put it on the list of what is asked in addition; the start of a session says so, and the verb keeps to it whoever runs it.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `the owner's rule always_ask names {verb}, and this call has no words of the owner; nothing was run`
- Next, for a lead: say to the owner what the call would do and run it again with --approved and the owner's own words; with a plan give --plan TOKEN too. Only the owner takes a verb off the list, in their own terminal (qargi prefs set --person always_ask-=VERB, or --project NAME)

### approval-missing

- Rule: An apply that the owner must approve is given the owner's own words with --approved.
- Why: the owner's words are the approval: a verb that needs them cannot be told they were given.
- Exit 1, live.
- Fields: `verb` (verb), `token` (token).
- Message: `{verb} needs --approved with the owner's own words`
- Next, for a lead: show the plan to the owner, wait for the answer, then apply with --plan {token} --approved and the owner's words

### approval-inside-run

- Rule: A member run, or a verb called inside an approved apply, never gives --approved.
- Why: an approval is the owner's, given in the lead's session for the plan the owner saw; qargi can detect a run or a nested call, not relayed words.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} was given --approved inside a member run or a nested call`
- Next, for a lead: report the refusal and the plan token in your report; the lead applies the plan after the owner approves it

### finish-needs-review

- Rule: feature finish needs a sign-off of exactly the head it merges, or the owner's words for a finish without a review.
- Why: somebody else has read the change before others get it: an accept of another head, of another review, or one beside a review that says revise is none. A missing review is something to get and not something to ask the owner for, and an approval of the finish in general does not replace it.
- Exit 1, live.
- Fields: `branch` (ref), `head` (sha).
- Message: `{branch} has no sign-off at its head {head} that counts, and nobody has asked the owner for a finish without a review`
- Next, for a lead: get the review, which is no question to the owner: qargi feature review NAME. On accept run the finish again with the same --plan TOKEN; on revise fix it, verify and review the new head. What the lines below name beside the review is for the owner. Only when the owner said exactly that, a finish without a review: qargi feature finish NAME --without-review shows the plan to ask with, and applies with --plan TOKEN --approved WORDS

### finish-needs-words

- Rule: feature finish goes without the owner's words only when all of its conditions hold.
- Why: a finish moves the development branch that others use: without words it only goes where the review and the checks are what decides, and the owner kept no question.
- Exit 1, live.
- Fields: `branch` (ref), `conditions` (label-list).
- Message: `the finish of {branch} has no words of the owner, and not every condition of one without them holds ({conditions})`
- Next, for a lead: show the owner the plan of qargi feature finish NAME with the reasons below, and apply it with --plan TOKEN --approved and the owner's own words. For deploy ask that one question and store the answer (qargi project set PROJECT branches.develop_deploys). For data and tool call the installed qargi with your own HOME and with no QARGI_HOME, QARGI_STATE, QARGI_CONF or GIT_DIR

### upgrade-needs-words

- Rule: An upgrade goes without the owner's words only when all of its conditions hold.
- Why: an upgrade puts changed rules into force for every project of this machine: without words it only goes forward on what the install follows, disturbs no suite and no member, and takes no question away.
- Exit 1, live.
- Fields: `conditions` (label-list).
- Message: `this upgrade has no words of the owner, and not every condition of one without them holds ({conditions}); nothing was changed`
- Next, for a lead: qargi upgrade with the same --branch or --tag and without --plan shows the plan and these conditions. Get the condition and apply with --plan TOKEN alone: for suite and member wait for the end, for followed and forward take the followed branch or a release tag that contains the installed commit, for tool and data call the installed qargi with your own HOME and with no QARGI_HOME, QARGI_STATE or QARGI_CONF. What the target asks less (table) and the owner's own rule (rule) are for the owner: show the plan and apply it with --approved and the owner's own words

### upgrade-rules-unread

- Rule: While the owner's rules are not understood as a whole, qargi is upgraded only to a signed tag.
- Why: an entry this version does not know could be one that asks more, so every rule that can ask reads as asking, upgrade_signed too; storing that rule again changes nothing while the entry is there.
- Exit 1, live.
- Fields: none.
- Message: `the target carries no valid signature of a key in use on this host, and the owner's rules are not understood as a whole, so upgrade_signed reads as required; nothing was changed`
- Next, for a lead: correct what the lines below name: the owner runs the command in a terminal that no session started (qargi prefs show lists what is stored), then plan again; or upgrade to a tag that is signed with a key of the owner signers file (qargi owner signers status lists the keys)

### upgrade-unsigned

- Rule: With the owner's rule upgrade_signed set to required, qargi is upgraded only to a signed tag.
- Why: the owner asked that nothing runs as the installed tool that no accepted key has signed; words at the upgrade do not replace the signature, so the way out is the rule.
- Exit 1, live.
- Fields: none.
- Message: `the target carries no valid signature of a key in use on this host, and the owner's rule upgrade_signed asks for one; nothing was changed`
- Next, for a lead: upgrade to a tag that is signed with a key of the owner signers file (qargi owner signers status lists the keys), or the owner takes the rule back in a terminal that no session started: qargi prefs set --person upgrade_signed=any (qargi prefs show says where the rule comes from)

## Class capability

### capability-unknown

- Rule: A capability verb names a capability that the records of its project hold.
- Why: the id is the one key of a need and its decision: a verb that went on without a record would decide, brief or close against no need, or bind a plan to a capability that is not there.
- Exit 1, live.
- Fields: `verb` (verb), `cap` (name), `project` (label).
- Message: `{verb}: the records of project {project} hold no capability {cap}`
- Next, for a lead: qargi capability list --project {project} lists the capabilities with their ids; run {verb} again with one of them; nothing was changed
- Printed at 1 site; the catalogue lists them.

### capability-state

- Rule: A capability verb runs only in the states it applies to.
- Why: a capability goes from open to decided and then to satisfied, declined or superseded, and a closed one is history: a decision taken again, or a brief or a closure before a decision, would rewrite what was decided.
- Exit 1, live.
- Fields: `verb` (verb), `cap` (name), `state` (enum:open,decided,satisfied,declined,superseded).
- Message: `{verb} does not apply to capability {cap}, which is {state}`
- Next, for a lead: qargi capability show {cap} prints its state and its decision; a need that a closed capability does not cover is a new one (qargi capability need); nothing was changed
- Printed at 1 site; the catalogue lists them.

### capability-action

- Rule: A capability decision takes an action its candidate allows, and a brief follows a decision to author.
- Why: a package or an agent tool is installed with a confirmation at the terminal and no review of its content, which only a candidate reviewed with the repository (the catalog) may skip; a candidate from a registry or from outside goes through an import and its review, and a brief is the task of an author.
- Exit 1, live.
- Fields: `verb` (verb), `cap` (name), `action` (enum:link,install,import,author,package,agent-tool,decline), `candidate_class` (enum:library,catalog,registry,external,author).
- Message: `{verb}: the action {action} does not apply to the {candidate_class} candidate of capability {cap}`
- Next, for a lead: qargi capability interpret {cap} lists each candidate with its class; decide link, install, import or author for a candidate outside the catalog, or decline, and brief only after a decision to author; nothing was changed
- Printed at 1 site; the catalogue lists them.

### capability-not-met

- Rule: A capability is satisfied only when the pack is linked and eligible on every target.
- Why: a pack that reaches one runtime of a role and not another leaves part of the role without it, so closure is proved per role and runtime and never claimed for a target it cannot prove.
- Exit 1, live.
- Fields: `verb` (verb), `cap` (name), `role` (label), `runtime` (label), `fact` (enum:linked,eligible).
- Message: `capability {cap} is not met for role {role} on runtime {runtime}: the pack is not {fact} there`
- Next, for a lead: qargi capability show {cap} prints the closure of each target; link the pack to the role, or decide on a candidate that runtime can take, then run qargi capability close {cap} again; the capability stays decided
- Printed at 1 site; the catalogue lists them.

## Class checkout

### checkout-tracked-conflict

- Rule: qargi writes a file of its own into a checkout only where the repository tracks nothing.
- Why: each file qargi writes in a checkout is hidden by its own line of the repository's exclude file, which cannot hide a tracked file; writing there would change the repository's own file.
- Exit 1, live.
- Fields: `verb` (verb), `path` (path).
- Message: `{verb}: the repository tracks {path}; nothing was written over it`
- Next, for a lead: leave the repository's file as it is (qargi packs check PROJECT reports it as tracked), or remove it from the repository in a commit of its own, then run {verb} again
- Printed at 1 site; the catalogue lists them.

## Class cut

### cut-not-covering

- Rule: The approval of a release cut covers only the steps its plan listed, while what the cut fixed still holds.
- Why: a cut approves one plan; a step that no longer matches it is a different plan.
- Exit 1, live.
- Fields: `verb` (verb), `step` (label).
- Message: `the approval of the release cut does not cover the step {step} of {verb}`
- Next, for a lead: run {verb} without the cut's token, show its own plan, and apply that with its token and the owner's words

### cut-lead-changed

- Rule: A release cut belongs to the lead that approved it.
- Why: the approval was given to that lead's plan.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `the release cut of {verb} was approved by another lead, or by a lead that cannot be told`
- Next, for a lead: plan {verb} again with its own token and take the owner's approval for it

### cut-branch-moved

- Rule: A release cut stands only while its branch is where the cut left it.
- Why: the owner approved the plan for that head.
- Exit 1, live.
- Fields: `verb` (verb), `ref` (ref).
- Message: `{ref} is not where the release cut left it`
- Next, for a lead: journal commits made on the branch with qargi release fix VER --record (push goes on under the cut while they stay inside the paths its plan named), or run {verb} with its own plan: shown, and approved anew

### cut-fix-outside

- Rule: A fix recorded on a release branch goes on under the cut's approval only when it stays inside the paths the cut named.
- Why: the cut approved a release, not a change of the code.
- Exit 1, live.
- Fields: `verb` (verb), `commits` (sha-list).
- Message: `the commits {commits} leave the paths the cut covers`
- Next, for a lead: run qargi release push VER without the cut's token: its own plan lists every commit and takes the owner's approval

## Class draft

### draft-run-unverified

- Rule: A run draft is taken from a run the lead verified and applied, at the tip its apply recorded.
- Why: a draft read from a branch name or from a member's clone could be other bytes than those the take-in checked; only the lead's apply record with the status done names a tip that was verified, and the run's own applied file proves nothing.
- Exit 1, live.
- Fields: `verb` (verb), `run` (name), `state` (enum:unregistered,unverified,unapplied,started,built,stale-generation,moved).
- Message: `{verb}: run {run} gives no draft to import ({state}); nothing was read`
- Next, for a lead: take the run in first (qargi local verify RUN, then qargi review apply RUN until it is done), then import from it again
- Printed at 1 site; the catalogue lists them.

### draft-live-source

- Rule: A member's draft is imported only from its verified run, never by an ordinary import of its files.
- Why: an ordinary import reads a working copy as it is now: in a member's run or under .qargi-drafts/ those are bytes that no verify or apply checked, perhaps edited after them, and the record would name a directory instead of the run; a source inside a run directory that the lead's registry names, or a SOURCE or --path with a .qargi-drafts component, is such a draft.
- Exit 1, live.
- Fields: `verb` (verb), `problem` (enum:run-directory,drafts-path).
- Message: `{verb}: the source is a member's draft ({problem}), which an ordinary import would read as it is now; nothing was read`
- Next, for a lead: take the run in (qargi local verify RUN, then qargi review apply RUN), then import the draft from it: qargi skill|tool import --from-run RUN --path .qargi-drafts/... --compatible LIST
- Printed at 1 site; the catalogue lists them.

### draft-binding

- Rule: A tool draft carries no vault binding.
- Why: a binding hands a secret to the server the draft names; a draft from a member, a registry or any other source starts with none, and the owner adds one afterwards by an edit and a seal whose review shows it.
- Exit 1, live.
- Fields: `verb` (verb), `tool` (name).
- Message: `{verb}: the tool draft {tool} carries vault_ids`
- Next, for a lead: remove vault_ids from the draft and import it; add the binding afterwards by an edit and qargi tool seal, whose review shows the change
- Printed at 1 site; the catalogue lists them.

### draft-write-ok

- Rule: A tool draft does not say write_ok.
- Why: write_ok lets a tool that writes run without asking; a draft from a member, a registry or any other source starts without it, and only the owner raises it, by an edit and a seal whose review shows it.
- Exit 1, live.
- Fields: `verb` (verb), `tool` (name).
- Message: `{verb}: the tool draft {tool} says write_ok`
- Next, for a lead: remove write_ok from the draft and import it; raise it afterwards by an edit and qargi tool seal, whose review shows the change
- Printed at 1 site; the catalogue lists them.

### draft-policy

- Rule: Every policy of a tool draft is always_ask.
- Why: an unattended policy lets a model call the tool without the owner seeing the call; a draft from a member, a registry or any other source starts by asking, and the owner raises a policy afterwards by an edit and a seal whose review shows it.
- Exit 1, live.
- Fields: `verb` (verb), `tool` (name).
- Message: `{verb}: the tool draft {tool} has a policy other than always_ask`
- Next, for a lead: set every policy of the draft to always_ask and import it; raise a policy afterwards by an edit and qargi tool seal, whose review shows the change
- Printed at 1 site; the catalogue lists them.

### draft-not-mergeable

- Rule: A branch that adds a path under .qargi-drafts/ is not merged.
- Why: a draft enters the library from its run by an import with its own review and plan; merged with the code it would ship pack content that nobody approved as a pack.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `files` (path-list).
- Message: `{verb}: {branch} adds {files} under .qargi-drafts/; nothing was merged`
- Next, for a lead: import the draft with qargi skill import or qargi tool import --from-run RUN, drop the draft from the branch (or delete the scratch branch), then run {verb} again
- Printed at 1 site; the catalogue lists them.

## Class feature

### feature-runs-open

- Rule: A feature is finished when none of its runs is open.
- Why: finishing now could leave work, reports or unreadable run records unresolved.
- Exit 1, live.
- Fields: `verb` (verb), `count` (count), `runs` (name-list).
- Message: `{count} run(s) of this feature are still open: {runs}`
- Next, for a lead: follow the advice for each run. If inspection failed, preserve that run and its output and inspect the private attempt and apply records

### join-too-many

- Rule: A join feature holds two features at most.
- Why: two reviewed features may share one whole-suite run, one finish and one approval, and never more than two: with more, one failure in any of them throws away the run of all, and one approval covers more heads than the owner can weigh at once.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `count` (count).
- Message: `{verb}: {branch} would join {count} features, and a join takes two at most; nothing was changed`
- Next, for a lead: finish the other features on runs of their own; to take a feature out of a join, rebuild the join branch without its merge

### join-member-moved

- Rule: A join is finished only while the head of each member feature is inside it.
- Why: the run of the join saw each member as it was merged; a commit made on a member afterwards was never run, reviewed or approved with the join, and the finish would land the member without it.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `member` (ref), `head` (sha).
- Message: `{verb}: the member {member} of {branch} is at {head}, which the join does not hold; nothing was changed`
- Next, for a lead: merge the member into the join again (qargi feature merge JOIN MEMBER), sync, verify, then finish

### join-other-feature

- Rule: A join holds the work of its members and of no other feature, and no member is a join itself.
- Why: finish checks the lead, the open runs and the head of each member, and lands each member, only for the features merged into the join as members: the work of another feature, carried in by a member that is a join itself, by a task branch based on it or by a merge of another subject, would land on the one run and the one approval unchecked, and its branch and lease would stay as if nothing had landed.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `feature` (ref).
- Message: `{verb}: {branch} would hold the work of {feature}, which is a join itself or not a member of the join; nothing was changed`
- Next, for a lead: merge each member straight into the join with qargi feature merge JOIN feature/NAME, never a join into a join; finish another feature on a run of its own, and rebuild the join without its work

### signoff-behind-develop

- Rule: A feature is reviewed when it holds develop.
- Why: finish refuses a feature behind develop, and the sync makes another head: the review would be spent on a head that cannot be merged.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref).
- Message: `{verb}: {branch} does not hold develop; no review was started`
- Next, for a lead: qargi feature sync NAME, run the covering checks of the merged head, then review it

### signoff-revised

- Rule: A review that says revise stands for its head.
- Why: no later accept of the same head outweighs it: asking again until a reviewer accepts would hide what the first one found.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `head` (sha).
- Message: `{verb}: a review of {branch} at {head} says revise; no other was started`
- Next, for a lead: settle the finding in a new commit (a fix, or a text that says why it is none), run the covering checks and review the new head; --again does not ask for another review of this head

### signoff-disputed

- Rule: An accept does not outweigh a review of the same head that says revise or may say it.
- Why: asking again until a reviewer accepts would hide what the first one found, so a head with both has no sign-off; a kept report whose verdict cannot be read may be such a review.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `head` (sha).
- Message: `{verb}: a review of {branch} at {head} says revise, or its verdict cannot be read, so an accept of that head is no sign-off`
- Next, for a lead: read the reports that the more lines name, settle the finding in a new commit (a fix, or a text that says why it is none), run the covering checks and review the new head

### signoff-history-damaged

- Rule: A sign-off counts only beside a history that can be read whole.
- Why: a line that cannot be read may be the review that says revise.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `head` (sha).
- Message: `{verb}: whether {branch} at {head} has a sign-off cannot be told: a part of the review history cannot be read`
- Next, for a lead: look at what the more lines name, then qargi history repair, which moves it to a file that is kept; the sign-offs of before it count no more, so review the head again

### signoff-not-taken

- Rule: A sign-off is written only for a whole review of exactly this head.
- Why: a review that did not run to its end, was of another commit, or left a changed CI definition out has not judged what would be merged.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `head` (sha), `why` (enum:prepare,reviewer,run,report,ci-definitions,head-moved,entry).
- Message: `{verb}: {branch} at {head} has no sign-off ({why})`
- Next, for a lead: clear what the more lines name, then run the same command again; --again closes the open review, keeps what it says and asks a new reviewer, unless it says revise, or its reviewer ended without a verdict that can be read and did not fail: the head needs a new commit then

### feature-merge-unverified

- Rule: A task branch is merged into a feature only when each of its runs passed local verify.
- Why: verify is what compares the refs of the repository with the ones the run was prepared on, so a run that never passed it may have moved a branch nobody looked at, and the merge would take its work in unchecked.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `count` (count), `runs` (name-list).
- Message: `{count} run(s) of {branch} have no passing verify: {runs}`
- Next, for a lead: run qargi local verify RUN for each run named (or qargi local clean RUN --discard for a run you dropped, which cannot pass verify), then run {verb} again; nothing was merged or changed

### task-check-missing

- Rule: The work of a task is merged only after its task check passed on it.
- Why: the member's own report of its check is a claim; the verdict that counts is the one qargi got on the commit that would be merged, in a sandbox.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `count` (count), `runs` (name-list).
- Message: `{verb}: {count} task(s) in {branch} have no task check for the work as it stands: {runs}`
- Next, for a lead: run the command that the line of each task above names (qargi review done), then {verb} again; nothing was merged or changed, and no option passes this

### task-check-failed

- Rule: The work of a task whose check failed is not merged.
- Why: the member's own report of its check is a claim; the verdict that counts is the one qargi got on the commit that would be merged, in a sandbox.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `count` (count), `runs` (name-list).
- Message: `{verb}: the task check of the work in {branch} failed ({count} task(s) without a pass): {runs}`
- Next, for a lead: read the log named above; send the task back, or commit a fix, then run the qargi review done that the line above names, and {verb} again: with --at BRANCH the check of the run is run where the fix is, and with --done and --why behind it a command that is itself wrong is replaced there. When the check cannot run in the sandbox, docs/flow/task-check.md says how it is made to; nothing was merged or changed, and no option passes this

### task-check-kept

- Rule: A task check that failed is not replaced by another one for the same content.
- Why: a check that says no would otherwise be answered with an easier one; the lead may correct a check, and then the work it judges is a commit with other content.
- Exit 1, live.
- Fields: `branch` (ref), `commit` (sha).
- Message: `review done: a task check of {branch} failed at {commit}, so no other check stands in for it there; nothing was changed or run`
- Next, for a lead: read the log named above; send the task back, or commit a fix on the task branch and run the same command again: it counts for the new content. When the work was reworked on another branch, --at BRANCH replaces the check there

### review-merge-behind

- Rule: A task is merged into the one branch of a plain project only while that branch stands where the checked work begins.
- Why: no whole-suite run follows the merge in such a project, so the tree that is merged has to be the tree the task check passed on.
- Exit 1, live.
- Fields: `branch` (ref), `into` (ref).
- Message: `review merge: {into} has moved on since {branch} was cut from it; nothing was merged`
- Next, for a lead: merge {into} into the task branch by hand (git worktree add DIR {branch}, then git -C DIR merge {into}), run qargi review done, whose check is due for the new content, and this command again; or discard the run and apply the work on the new {into}

### merge-tree-unexpected

- Rule: A merge given --expect-tree moves a ref only when the merge has that tree.
- Why: a pass counts only for the exact tree it ran on, and --expect-tree names the tree the gates passed; a merge of another tree would put on the branch a tree no gate passed.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `tree` (sha), `expected` (sha).
- Message: `{verb}: the merge of {branch} has the tree {tree}, not {expected} (--expect-tree); nothing was moved`
- Next, for a lead: find why the merge differs (the branches moved since the gates ran, a conflict resolved by hand, a replace ref, a hook), run the gates on the tree the merge has, then run {verb} again with --expect-tree naming the tree that passed; nothing was moved, tagged or pushed

### finish-tree-unverified

- Rule: feature finish moves develop only to a merge whose tree is the tree the whole suite passed on.
- Why: a pass counts only for the exact tree it ran on: the merge into develop must have the tree of the feature head that was merged and the tree the whole-suite record of the feature holds, or develop would get a tree the suite never ran on.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `tree` (sha), `expected` (sha), `against` (enum:head,record-tree).
- Message: `{verb}: the merge of {branch} into develop has the tree {tree}, not {expected} ({against}); this run moved nothing`
- Next, for a lead: find what made the merge differ (a replace ref of the feature head, a hook, a record of another head), remove the cause, run qargi feature verify NAME on the head, then run {verb} again; develop and its whole-suite record were not changed here

### finish-suite-unproven

- Rule: feature finish takes its steps only on one whole-suite record that is a pass at the feature head it merges.
- Why: a pass counts only for the exact tree it ran on, and a failed step stops the run: a run that failed, ran at another head, ran another test command or another verify.environment, a pass whose record holds no tree (an older qargi wrote it, so it shows no tree the suite ran on), or no run at all, is no evidence for the merge, and the record the finish carries to develop must be the very pass it checked.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `head` (sha).
- Message: `{verb}: the whole-suite record of {branch} is no pass at the feature head {head}; this run moved nothing`
- Next, for a lead: run qargi feature verify NAME on the head and let it pass (a record with no tree is verified again too), then run {verb} again; a finish that was cut off is completed by the same command once the record passes at its head

### finish-develop-behind-origin

- Rule: feature finish merges into develop only when develop holds what origin/develop holds.
- Why: the push of develop would be refused, or would leave out the commits origin has, and the whole-suite run of the feature never saw them; origin is asked with git ls-remote and never fetched before the token and the tree gates, so a tip this repository does not have cannot be shown to be in develop.
- Exit 1, live.
- Fields: `verb` (verb), `tip` (sha), `cause` (enum:tip-not-here,tip-not-in-develop).
- Message: `{verb}: develop is behind or differs from origin/develop, which is at {tip} ({cause}); nothing was fetched or changed`
- Next, for a lead: reconcile them first: git fetch origin, then bring develop to what origin/develop holds (a fast-forward, or a merge of origin/develop into develop); when develop moved, run qargi feature sync NAME and qargi feature verify NAME, then run {verb} again. A dry run reports this as the apply does, and neither fetches

### finish-head-replaced

- Rule: feature finish takes its steps only for a feature head that has no replace ref.
- Why: a replace ref can keep the root tree of the verified head and change its parents or its message: git then merges and compares a commit other than the one the suite ran on, so the trees agree while the merge takes older contents.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `head` (sha).
- Message: `{verb}: the verified feature head {head} of {branch} has a replace ref; this run moved nothing`
- Next, for a lead: find who made the replace ref (git replace --list) and why, remove it (git replace -d HEAD), then run {verb} again

### finish-graft-file

- Rule: feature finish takes its steps only in a repository that has no graft file.
- Why: a graft file (info/grafts) changes the parents git reads for a commit even with replace objects off: the ancestry check, which reads the stored commits, would find develop in a feature head that does not hold it, and the merge into develop would drop what develop gained while its tree is still the tree the suite passed on.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref).
- Message: `{verb}: the repository has a graft file, which changes the parents git reads for {branch} and develop; this run moved nothing`
- Next, for a lead: find who made the graft file (git rev-parse --git-path info/grafts) and why, then remove it or convert it with git replace --convert-graft-file (finish reads the stored commits with replace objects off), and run {verb} again

### finish-secret-scan

- Rule: feature finish and release finish push or move a branch only when the secret scan of exactly the commits they put on it passes.
- Why: a secret that reaches origin is exposed whatever is done after it, and a missing or skipped secret scan is a failed check, never a pass: the scan (qargi secret-scan, over gitleaks, with the project's allowlist kept outside the repository) covers every commit the push of each branch the finish pushes can send, up to its new tip: from the tip of the branch where the push goes, asked live (at every push address when origin pushes elsewhere than it fetches: a pushurl, a pushInsteadOf or a second url); for a branch the repository pushed to lacks, from the commits it has on any ref; else the whole history of the new tip; and when nothing is pushed, from the branch before the merge to the merge. gitleaks not on PATH, a scan that errs or a finding the allowlist does not allow refuses before the intent record, a tag, the push or any ref.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `base` (sha), `tip` (sha), `outcome` (enum:findings,not-run), `not_allowed` (count), `verdict` (name).
- Message: `{verb}: the secret scan of the commits for {branch} ({base}..{tip}) did not pass: {verdict}; nothing was pushed, tagged or moved`
- Next, for a lead: with findings, take each secret out of those commits before anything is pushed (rewrite them, and rotate a secret that was real); a value that only looks like a secret is reworded, never added to the allowlist; when the scan did not run, install gitleaks (qargi doctor names it) or mend what the verdict names; then run {verb} again. qargi secret-scan --project PROJECT --range BASE..TIP, in the repository, repeats the scan

### finish-trailer-rejected

- Rule: With review.trailer_policy reject, a commit that carries a refused attribution line does not reach a long-lived branch through a finish.
- Why: the project refuses such lines in the work members return, and the lead's own commits and merges reach develop and master through the same finish; once a commit is on a long-lived branch its message cannot be changed without rewriting pushed history, so the branch is stopped while only a short-lived branch holds it.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `count` (count), `commits` (sha-list).
- Message: `{verb}: {count} commit(s) of {branch} carry an attribution line the project refuses (review.trailer_policy reject): {commits}; nothing was run, merged, moved or pushed`
- Next, for a lead: reword each commit named, on {branch} only (no long-lived branch holds it), verify the new head, then run {verb} again; the line under more names the commands

### push-secret-scan

- Rule: a verb that pushes commits to origin outside a finish (release push and release fix --push, release site, and feature start, merge and sync under branches.push_features) or writes a request for such a push (push-request feature and develop) goes on only when the secret scan of what the push sends passes.
- Why: a secret that reaches origin is exposed whatever is done after it, and a missing or skipped secret scan is a failed check, never a pass: right before the push the scan (qargi secret-scan, over gitleaks, with the project's allowlist kept outside the repository) covers every commit the push can send, up to the head pushed: from the tip of the branch where the push goes, asked live (at every push address when origin pushes elsewhere than it fetches: a pushurl, a pushInsteadOf or a second url), else from the tip there of the branch it was cut from (develop, or master for a release or a hotfix), else the whole history of the head; gitleaks not on PATH, a scan that errs or a finding the allowlist does not allow refuses before the push.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `base` (sha), `tip` (sha), `outcome` (enum:findings,not-run), `not_allowed` (count), `verdict` (name).
- Message: `{verb}: the secret scan of the commits a push of {branch} sends ({base}..{tip}) did not pass: {verdict}; nothing was pushed`
- Next, for a lead: with findings, take each secret out of those commits before anything is pushed (rewrite them, and rotate a secret that was real); a value that only looks like a secret is reworded, never added to the allowlist; when the scan did not run, install gitleaks (qargi doctor names it) or mend what the verdict names; then run {verb} again, or the verb that pushes the branch. qargi secret-scan --project PROJECT --range BASE..TIP, in the repository, repeats the scan

### verify-tree-unknown

- Rule: feature verify, release verify and suite run --at run their command and record its result (a record of the branch, a line of the history) only on a checkout whose tree they established.
- Why: a pass counts only for the exact tree it ran on: a checkout that a hook changed, or whose cleanliness git could not report, is not the tree of the head, and a pass recorded for it would stand for a tree the suite never ran on (feature finish would merge it, a release would be cut from it); a check of suite run --at is evidence for the tree of its commit and is held to it the same way.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `cause` (enum:checkout-changed,status-failed,tree-unread).
- Message: `{verb}: the tree of the checkout of {branch} could not be established ({cause}); the suite, or the command of a check of suite run --at, was not run and nothing was recorded`
- Next, for a lead: remove the cause (a post-checkout hook that changes tracked files, an index git cannot read), then run {verb} again (a check: suite run with the same --at); an earlier record of the branch is left as it was

### verify-not-finishable

- Rule: feature verify starts a whole-suite run only on a head that feature finish would take today, apart from what the run itself decides, unless the run is a deliberate checkpoint (--checkpoint).
- Why: a pass counts only for the exact commit it ran on, so a run on a head that finish would refuse for an open run, a develop it does not hold, a graft file, a replace ref, a draft or duplicate changelog numbers ends in a pass nobody can finish on: the fix is a new commit or a step outside the feature, and the hours of the run are lost; the checks are the ones finish makes before it reads the record, made earlier and nothing more.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `checks` (label-list).
- Message: `{verb}: feature finish would refuse {branch} today ({checks})`
- Next, for a lead: clear each check as its line under more says (the command is named there), then run {verb} again; with --checkpoint the run is a deliberate checkpoint instead: it runs, its pass is an ordinary pass, and feature finish makes these checks again

### remote-verify-unreachable

- Rule: feature verify --on DEST goes on only with an answer of qargi suite serve on the other host.
- Why: without an answer nothing is known of that host, and a guess (that nothing runs there, that it is set up the same) would cost a run of an hour or more or show a result nobody signed.
- Exit 1, live.
- Fields: `host` (name), `cause` (enum:timeout,no-connection,no-qargi,no-answer).
- Message: `feature verify --on {host}: no usable answer came from there ({cause}); nothing is recorded here`
- Next, for a lead: try the same call by hand, ssh DEST qargi suite serve </dev/null (it says that the request is invalid when all is well): ssh must reach the host without a question (BatchMode), qargi must be on the PATH of a shell that is not a login shell, and be of the same version; then run the same command again, or verify here with qargi feature verify NAME

### remote-verify-refused

- Rule: feature verify --on DEST takes no result from a host that refused the request.
- Why: the other host checks the request whole and refuses what it cannot run or sign, so there is no run whose result could count.
- Exit 1, live.
- Fields: `host` (name), `cause` (label).
- Message: `feature verify --on {host}: that host refused the request ({cause}); nothing is recorded here`
- Next, for a lead: correct there what its text names (its signing key, the repository it can read, room in its state directory), then run the same command again, or verify here with qargi feature verify NAME

### remote-verify-host-unknown

- Rule: A whole-suite run is asked only of a host whose answer names a key the owner accepted; that it holds the key shows in the signature of the result.
- Why: the pass that comes back counts for a finish on that signature alone, so whose key it is was decided by the owner before the run, never by the answer itself.
- Exit 1, live.
- Fields: `host` (name), `cause` (enum:no-key,unknown,key-differs).
- Message: `feature verify --on {host}: its answer names no key that the owner accepted for the whole-suite runs of the project ({cause}); no commit was sent there and nothing is recorded`
- Next, for a lead: the text above names the command for the owner (qargi marshal signers add --suite, or qargi marshal key init on that host when it has no key); compare the key with the file on that host first; then run the same command again, or verify here with qargi feature verify NAME

### remote-verify-differs

- Rule: A whole-suite run on another host counts only when that host has the same project, test command, verify.environment, qargi and doctor lines as this one.
- Why: a pass under another command, with other tools or by other code of qargi says something about another setup and not about the one this host would have used.
- Exit 1, live.
- Fields: `host` (name), `what` (enum:doctor,doctor-missing,qargi,project,command,environment,identity).
- Message: `feature verify --on {host}: the two hosts are not the same ({what}); nothing is recorded here`
- Next, for a lead: make equal what the text names: install the same version of the tool or of qargi on both hosts, or store the same answer on both (qargi project set PROJECT); a doctor whose lines hold a path, a time or a name of the host prints stable lines instead; then run the same command again (with --again when a result is stored there), or verify here with qargi feature verify NAME

### remote-verify-no-reference

- Rule: A pass from another host is taken only when this host knows, from a whole-suite pass of its own on develop, which lines it leaves out itself.
- Why: a suite that skips a case still passes; only the list of this host tells a case that never runs here either from one that was skipped there and hides a failure.
- Exit 1, live.
- Fields: `project` (name), `cause` (enum:none,not-in-history).
- Message: `feature verify --on: {project} has no list of the lines not run here that the feature can be compared with ({cause}); nothing was sent or run`
- Next, for a lead: a local whole-suite pass that lands on develop makes the list, when the suite reports what it did not run (docs/reference/skip-report.md): verify this feature here and finish it on the owner's words (qargi feature verify NAME; a list with lines in it is made or gets more of them in no other way); for a list that is not in the history of the feature, qargi feature sync NAME; then run the same command again

### remote-verify-skips

- Rule: A pass from another host counts only when it left out nothing that this host runs, and says so in a complete list.
- Why: a case that was skipped there was not tested anywhere, and a list that is missing or lost its lines cannot show it: such a pass would stand for more than was run.
- Exit 1, live.
- Fields: `host` (name), `what` (enum:missing,empty,short,extra).
- Message: `feature verify --on {host}: the lines that were not run there do not allow the pass to count here ({what}); nothing is recorded`
- Next, for a lead: install there what the lines name, and let the doctor command of the project name that tool too, then run the same command with --again; when the feature itself adds a line that is not run, or for a list that the suite did not write, verify here with qargi feature verify NAME

### remote-verdict-invalid

- Rule: A result from another host is taken only when it is the signed result of exactly the commit, tree, command and verify.environment that this host asked for.
- Why: a pass counts for the exact commit it was made on; one of another commit, one that the accepted key did not sign or one with a waived part of verify.environment proves nothing about the head that a finish would merge.
- Exit 1, live.
- Fields: `host` (name), `cause` (enum:document,project,commit,tree,command,environment,time,signature,waived).
- Message: `feature verify --on {host}: the result that came from there cannot be taken ({cause}); nothing is recorded`
- Next, for a lead: for time, set the clocks of the two hosts; for signature, look whether the key of that host was replaced or its result file changed; then run the same command with --again for a new run, or verify here with qargi feature verify NAME

### finish-remote-unproven

- Rule: feature finish takes a pass from another host only while its record says what was signed there and the owner still accepts the key.
- Why: the record is a file of this host; what makes the pass of another host count is the signed text in it, so an edited record or a key that the owner took back leaves no pass at that head.
- Exit 1, live.
- Fields: `verb` (verb), `branch` (ref), `head` (sha).
- Message: `{verb}: the recorded whole-suite pass at the head {head} of {branch} was made on another host and does not count; this run moved nothing`
- Next, for a lead: run the whole suite of that head again, here with qargi feature verify NAME or there with qargi feature verify NAME --on DEST, then run {verb} again; when the key was taken back by mistake the owner accepts it again (qargi marshal signers add --suite)

### push-request-unset

- Rule: a push request needs the project answer push_request, with mailbox, project and role.
- Why: without it nothing says where the answers arrive and which of them are for this lead, and a request whose answer cannot be read must not be sent.
- Exit 1, live.
- Fields: none.
- Message: `the project answer push_request is missing or incomplete, so there is no way out for a request; nothing was sent`
- Next, for a lead: where the lead cannot push and a program outside does it, store where that program puts its answers: qargi project set PROJECT push_request '{"mailbox": "/path/mailbox", "project": "NAME", "role": "ROLE"}', with the project and the role as that program writes them in its answers (docs/flow/push-requests.md). Where the lead can push, use qargi feature finish

### push-request-shape

- Rule: a push request is written only for commits that the program outside takes by the form.
- Why: what is refused there comes back late and without the session's context, so everything that can be checked here is checked before anything is written; a check that fails or cannot be made refuses, and nothing waives it.
- Exit 1, live.
- Fields: `verb` (verb), `cause` (enum:name,tip,not-full,not-here,nothing,not-forward,develop-not-contained,develop-unpushed,owner-first,origin-unknown,parents,message,head-differs,feature-not-passed,members,request-path,screen,review,size).
- Message: `{verb}: the commits do not fit a push request ({cause}); nothing was sent`
- Next, for a lead: mend what the line above names, verify the feature again when its commits changed, and run {verb} again

### push-request-no-finish

- Rule: a push of develop is requested only for a merge that feature finish put on the ref of the merges on their way.
- Why: the finish checks the review, the owner's rules and the plan, and its line in the ref journal is the only proof of that; a merge made by hand has none.
- Exit 1, live.
- Fields: none.
- Message: `only feature finish sends this merge, and nothing shows that it did all of its checks for this request; nothing was sent`
- Next, for a lead: run qargi feature finish NAME: it makes the merge with its line in the journal, and sends the request itself. Do not make the merge or the journal line by hand

### push-request-final

- Rule: a commit whose answer cannot change is not requested again.
- Why: a commit whose run failed stays failed under every branch name and with every new request, and a request that the program does not support stays unsupported.
- Exit 1, live.
- Fields: `branch` (ref), `word` (enum:run-failed,not-supported,ended).
- Message: `{branch}: no further request can change what became of this commit ({word}); nothing was sent`
- Next, for a lead: do what the line under more says; a new commit is verified and requested

### push-request-suite

- Rule: a push request needs the whole-suite result that feature finish needs.
- Why: a pass counts only for the tree it ran on, with the tests and the environment as they are now.
- Exit 1, live.
- Fields: `branch` (ref), `head` (sha).
- Message: `the whole suite has no pass of {branch} at {head} that counts; nothing was sent`
- Next, for a lead: run qargi feature verify NAME at that head and let it pass, then request again

### push-request-open

- Rule: one push request is open at a time.
- Why: the program outside reads only the newest commit of the request branch, so a second request could hide one that it has not read.
- Exit 1, live.
- Fields: `branch` (ref).
- Message: `the request of {branch} has no answer yet; nothing was sent`
- Next, for a lead: read the answers (qargi push-request answer); when none came for long, send the open request again as the line above says. When the person says that none will come, they close it with qargi push-request looked

### push-request-unclear

- Rule: after an unclear answer nothing is sent, of whatever branch, before a person has looked.
- Why: nobody knows whether origin took the commit; a word that this version does not know and an answer that cannot be read are no better.
- Exit 1, live.
- Fields: `branch` (ref).
- Message: `the last answer about {branch} needs a person; nothing was sent`
- Next, for a lead: show the person qargi push-request answer. They look at origin; then qargi push-request looked prints a plan, and with --plan TOKEN --approved and their words the same request may be sent again

### push-request-branch

- Rule: the request branch holds requests only and is never checked out.
- Why: a commit on it with other files is refused outside, and work done on it would be lost or merged by mistake.
- Exit 1, live.
- Fields: `branch` (ref).
- Message: `{branch} cannot take a request; nothing was sent`
- Next, for a lead: leave the branch in the work tree that holds it (git switch), or name another one: qargi project set PROJECT push_request.branch NAME

### push-request-mailbox

- Rule: a push request is sent only when the answers can be read.
- Why: the answers say whether a request may be sent again.
- Exit 1, live.
- Fields: none.
- Message: `the mailbox of the answers cannot be read; nothing was sent`
- Next, for a lead: see that the directory of the answer push_request.mailbox exists here, is no link and can be read; when the program outside makes it, tell the person who looks after it. While a finish waits, the answer push_request cannot be changed: put a directory that was moved back at its path, with its files. When it is gone for good, its answers are lost: make an empty one there, and before any other call a person looks at origin and ends the finish with qargi feature finish NAME --origin-has or --origin-lacks

### push-request-record

- Rule: a kept push request is sent again byte for byte.
- Why: the program outside knows a request by its bytes and its nonce, so a changed one is another request.
- Exit 1, live.
- Fields: none.
- Message: `a kept push request is damaged; nothing was sent`
- Next, for a lead: tell the person, who looks at origin: what is kept can no longer show what was sent. Move the files of that request out of STATE/push-requests/PROJECT once they know what origin holds

### push-request-none

- Rule: qargi push-request answer and looked are about a request that was made here.
- Why: an answer without its request says nothing.
- Exit 1, live.
- Fields: none.
- Message: `no push request here fits the call`
- Next, for a lead: qargi push-request answer without a branch shows the newest request; qargi push-request feature NAME makes one

### finish-request-record

- Rule: a finish that waits for origin is gone on with from its record, or not at all.
- Why: the record says which merge was sent to origin; one that is damaged or of another version must not be taken for none, or a second merge would be made.
- Exit 1, live.
- Fields: none.
- Message: `the record of this finish cannot be used; nothing was changed`
- Next, for a lead: use the version of qargi that wrote it. When the record is damaged, show the person the line above: they look at what origin's develop holds before anybody removes the file

### finish-request-base

- Rule: a finish for a push request starts from the commit that origin's develop is known to have.
- Why: the push then holds the reviewed feature and its merge and nothing else; origin cannot be asked from here, so what an answer said or refs/remotes/origin/develop shows is what counts.
- Exit 1, live.
- Fields: `cause` (enum:unknown,differs).
- Message: `develop here is not known to be where origin's develop is ({cause}); nothing was changed`
- Next, for a lead: bring in what origin holds, so that refs/remotes/origin/develop stands there, and develop here to the same commit; then qargi feature sync NAME, verify and request it again

### finish-request-setting

- Rule: no other project setting contradicts push_request.
- Why: with branches.push_develop false nobody meant develop to reach origin, and a request would send it there; the shared marshal writes to origin on nearly every action, which this seat cannot.
- Exit 1, live.
- Fields: `cause` (enum:push-develop,marshal).
- Message: `a setting of the project contradicts push_request ({cause}); nothing was changed`
- Next, for a lead: ask the owner which of the two holds. For push-develop: qargi project unset PROJECT push_request, or qargi project set PROJECT branches.push_develop true (feature finish still pushes nothing itself while push_request is set). For marshal: qargi marshal disable

### develop-next-busy

- Rule: one merge into develop waits for origin at a time.
- Why: the second would need the first as its parent, and nobody knows yet whether origin takes that one.
- Exit 1, live.
- Fields: `branch` (ref).
- Message: `the finish of {branch} waits for origin; nothing was changed`
- Next, for a lead: go on with the finish that waits (qargi feature finish with its name). After it has landed, sync this feature, verify and request it, then finish it

### develop-next-unknown

- Rule: only feature finish moves the branch where a merge waits for origin.
- Why: a commit there that no finish explains is somebody's work, or a merge that passed no check: it is neither sent nor overwritten.
- Exit 1, live.
- Fields: `commit` (sha).
- Message: `the branch of the waiting merge stands at {commit}, which no finish here explains; nothing was changed`
- Next, for a lead: see with qargi feature list that no finish waits: while one does, that branch is its merge and stays. Else find out who put that commit there, keep it on a branch of its own if it is wanted, remove the branch of the waiting merge, and run the finish again

### develop-next-moved

- Rule: develop here goes forward to the merge that origin took, and is never reset.
- Why: commits that develop here gained meanwhile would be lost, and origin does not have them.
- Exit 1, live.
- Fields: `branch` (ref).
- Message: `origin took the merge of {branch}, and develop here has other commits since; develop was not moved`
- Next, for a lead: show the owner the commits named above. Put them on a branch of their own and develop back to where the finish began, on the owner's word; then run the same finish again

### finish-request-waits

- Rule: while a finish waits for origin, its record stays where it is, under a version that can read it.
- Why: the record alone says which merge was sent; elsewhere, or under a version without this finish, the merge would land on origin and nobody here would know it.
- Exit 1, live.
- Fields: none.
- Message: `a finish waits for origin; nothing was changed`
- Next, for a lead: end the finish that the line above names first: qargi feature finish with its name reads the answer; qargi feature list shows every one that waits

### develop-run-failed

- Rule: while the run of a merge that origin holds has failed, only the feature that mends develop is finished.
- Why: another merge on top hides which change broke develop.
- Exit 1, live.
- Fields: `commit` (sha).
- Message: `the run of develop failed at {commit}; nothing was changed`
- Next, for a lead: mend it on a feature that contains that commit, with the usual review, verify and request, and finish that one with --fixes-develop; no question to the owner, who gets a report

## Class guard

### ro-write-outside

- Rule: A read-only run writes only OUT and TMP.
- Why: a review that changes the code it reviews is no longer a review.
- Exit 2, live.
- Fields: none.
- Message: `a read-only run may not write outside OUT and TMP`
- Next, for a lead: write the report in OUT; to test patches make a copy in TMP and work there
- Printed at 4 sites; `qargi help guard` says what a member's guard refuses.

### ro-second-tree

- Rule: A read-only run makes no second tree of the clone inside the clone.
- Why: a clone or an init made inside the clone, or a worktree added from it, changes the clone a review is held to; the tree is made in TMP.
- Exit 2, live.
- Fields: none.
- Message: `a read-only run may not make a second tree (clone, init or worktree) inside the clone`
- Next, for a lead: clone into TMP with git -C TMP clone CLONE x, then work in TMP/x
- Printed at 1 site; `qargi help guard` says what a member's guard refuses.

### ro-env-restricted

- Rule: A read-only run does not assign the variables that decide what runs.
- Why: PATH, HOME, TMPDIR and the git and loader variables decide which program a command is; a test is run without assigning TMPDIR: command dispatch sets it to the run's TMP, and an in-session member checks the TMPDIR it inherited.
- Exit 2, live.
- Fields: none.
- Message: `a read-only run may not assign this variable`
- Next, for a lead: pass the path as an argument instead of assigning the variable
- Printed at 1 site; `qargi help guard` says what a member's guard refuses.

### member-push

- Rule: A member never pushes.
- Why: the lead's branches are the lead's; a member hands patches back.
- Exit 2, live.
- Fields: none.
- Message: `a member may not push`
- Next, for a lead: return patches in OUT; the lead takes them in
- Printed at 1 site; `qargi help guard` says what a member's guard refuses.

### member-lead-verb

- Rule: A member does not run the lead's verbs.
- Why: the lead's verbs change the project's records, runs and branches.
- Exit 2, live.
- Fields: none.
- Message: `a member may not run this verb`
- Next, for a lead: report what you need in your task output; the lead, or the owner for a skill, runs the verb
- Printed at 48 sites; `qargi help guard` says what a member's guard refuses.

### member-run-record

- Rule: A member does not write the lead's run records.
- Why: the run directory is the member's to write, and the lead's registry is the lead's.
- Exit 2, live.
- Fields: none.
- Message: `a member may not write this run record`
- Next, for a lead: write your outputs in OUT and report; the lead's registry records the run
- Printed at 4 sites; `qargi help guard` says what a member's guard refuses.

### member-box-envelope

- Rule: Under the member sandbox a member's shell command runs only inside its envelope.
- Why: the box holds the shell: a command outside it would run as the lead's user, with everything that user can reach.
- Exit 2, live.
- Fields: none.
- Message: `a shell command outside the envelope of the member sandbox`
- Next, for a lead: write the command between the BOX: line of your CARD and a last line QARGI_BOX
- Printed at 2 sites; `qargi help guard` says what a member's guard refuses.

### member-box-run

- Rule: A member works only in an open run of its own project and role.
- Why: the box shows one run: a run the lead's registry does not name as written, a closed one, one of another project or role, a write run for a read-only member or another run than the one the call is made in is not the member's.
- Exit 2, live.
- Fields: none.
- Message: `a member may not work in this run`
- Next, for a lead: name your own run in the envelope, as the RUN of your task block gives it, and work in its clone, OUT and TMP
- Printed at 3 sites; `qargi help guard` says what a member's guard refuses.

### member-box-path

- Rule: Under the member sandbox a file tool reaches only what the box of the member's run shows.
- Why: the guard holds the file tools to the view the box gives the shell: the clone, OUT and TMP of the run and what the box binds read-only.
- Exit 2, live.
- Fields: none.
- Message: `a file tool may not reach this path under the member sandbox`
- Next, for a lead: name a path in the clone, OUT or TMP of your run, or read it with a shell command in the envelope
- Printed at 4 sites; `qargi help guard` says what a member's guard refuses.

### member-hook-stale

- Rule: A member's hook command names its project and roles.
- Why: without the project the guard cannot tell whether the member sandbox holds the member, so a member file rendered before every hook command named it is refused in a member's run.
- Exit 2, live.
- Fields: none.
- Message: `a hook command that names no project may not run in a member's run`
- Next, for a lead: report it in your task output; the lead refreshes the member (qargi agent refresh NAME --project P)
- Printed at 1 site; `qargi help guard` says what a member's guard refuses.

### member-run-owner

- Rule: One agent works in one run, and one run has one agent.
- Why: members of a session all start in the project's directory, so the run is known only by the path a call names; the first call that names a run ties the agent to it, and without that a member could reach the run of another one of its role.
- Exit 2, live.
- Fields: none.
- Message: `the run is another agent's, or the agent has another run`
- Next, for a lead: work in your own run only, the RUN of your task block, or stop and report it: when you were sent into a second run, the lead starts a new agent for that one (a reassign does not help); when another agent holds your run, the lead frees it with qargi local reassign RUN
- Printed at 5 sites; `qargi help guard` says what a member's guard refuses.

### member-run-owner-record

- Rule: The record of the agents and their runs is readable and writable, and by its owner alone.
- Why: a call that cannot be tied to one agent and one run could be a call in another member's run.
- Exit 2, live.
- Fields: none.
- Message: `the record of the agents and their runs cannot be used`
- Next, for a lead: report it in your task output; the lead looks at the file the text names, and starts a new agent for the run after qargi local reassign RUN
- Printed at 6 sites; `qargi help guard` says what a member's guard refuses.

### member-agent-id

- Rule: The hook's input names the agent that makes the call.
- Why: two agents of one member differ in nothing else, so without the id nothing keeps them apart; a session that was itself started as an agent has the member's name and no id.
- Exit 2, live.
- Fields: none.
- Message: `the hook's input names no agent`
- Next, for a lead: report it in your task output; the administrator corrects the managed hook or the runtime's definition, a client too old to name the agent in the hook's input is updated, and a member is started as an agent of a session, not as the session itself
- Printed at 3 sites; `qargi help guard` says what a member's guard refuses.

### member-managed

- Rule: Under a managed hook every call is tied to one registered member, or refused.
- Why: where managed settings let only the administrator's hooks run, the member's own hook command, which names its project, roles and class, does not run; the managed hook knows the member by name and by the directory of its session, and members of several projects have the same name.
- Exit 2, live.
- Fields: none.
- Message: `a managed hook's call cannot be tied to one registered member`
- Next, for a lead: report it in your task output; the lead dispatches a member that qargi agent list names, from a session started in the repository of its project
- Printed at 3 sites; `qargi help guard` says what a member's guard refuses.

### member-managed-shared

- Rule: Under a managed hook the directory of the session belongs to one project.
- Why: two projects registered on one repository both claim a session started there, and the member of one of them could be judged by the rules of the other.
- Exit 2, live.
- Fields: none.
- Message: `the session's directory belongs to more than one project`
- Next, for a lead: report it in your task output; the lead starts the session in a worktree that qargi makes for the project (qargi feature start NAME --project P --worktree), or gives each project a checkout of its own (qargi project set P repo.path DIR)
- Printed at 1 site; `qargi help guard` says what a member's guard refuses.

### member-managed-record

- Rule: Under a managed hook the records that say what a member may do are readable and valid.
- Why: the project, the roles and the class of a call come from the registry of members, the answers of the projects and the roles; with one of them unreadable the call could be judged more loosely than the member's own hook would.
- Exit 2, live.
- Fields: none.
- Message: `a record a managed hook's call is judged by cannot be used`
- Next, for a lead: report it in your task output; the lead repairs the record the text names (a role: qargi role check; a member: qargi agent add NAME --project P --roles R)
- Printed at 6 sites; `qargi help guard` says what a member's guard refuses.

### member-managed-hook

- Rule: A managed hook hands over what the guard finds the member by.
- Why: the guard takes the member's name from the hook's input and the directory of the session from the hook's environment; without them nothing reliable says whose the call is.
- Exit 2, live.
- Fields: none.
- Message: `the managed hook does not give the guard what it needs`
- Next, for a lead: report it in your task output; the administrator corrects the managed hook or the runtime's definition (qargi doctor, row managed-hooks)
- Printed at 5 sites; `qargi help guard` says what a member's guard refuses.

### member-managed-variable

- Rule: Under a managed hook a command outside the envelope expands no variable the hook does not see.
- Why: the managed hook may run without the environment of the member's shell, so a variable that names a key or a record of the lead would pass where the member's own hook refuses it.
- Exit 2, live.
- Fields: none.
- Message: `the command expands a variable the managed hook does not see`
- Next, for a lead: write the value out, or set the variable in the same command, on a path that surely runs, before its first use (after a read from a file, which may fail, write || exit); put a test or a print of it in a call of its own; text that only holds a $NAME goes to a file with your file tool
- Printed at 2 sites; `qargi help guard` says what a member's guard refuses.

## Class lead-state

### lead-state-member-run

- Rule: The lead's state is exported and imported by the lead, never in a member's run.
- Why: a bundle holds the lead's records, answers and unpushed work, and an import writes into the lead's state and repository; a member returns its findings in its task output.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `{verb} is not available in a member run`
- Next, for a lead: run it in the lead's own session, outside every run directory of qargi local prepare

### lead-state-out-invalid

- Rule: A bundle of the lead's state is written only into a new or empty directory outside every repository and the qargi directories.
- Why: a bundle holds goals, plans, records and unpushed work that must not end up in a repository or among the state it was made from, and an export never writes over a file.
- Exit 1, live.
- Fields: `verb` (verb), `path` (path), `why` (enum:link,not-a-directory,not-empty,no-parent,not-writable,inside-qargi,inside-repository).
- Message: `{verb}: the directory {path} cannot take the bundle ({why}); nothing was written`
- Next, for a lead: name a new or empty directory in a scratch place outside every repository and outside the qargi directories, then export again

### lead-state-unportable

- Rule: The answers a bundle carries name no absolute path outside QARGI_HOME, the repository and the work tree.
- Why: a bundle resolves inside any sandbox that sets the three roots; a path of this machine outside them would point nowhere, or somewhere else, in the new seat.
- Exit 1, live.
- Fields: `verb` (verb), `answer` (name), `path` (path).
- Message: `{verb}: the answer {answer} names {path}, outside QARGI_HOME, the repository and the work tree; nothing was written`
- Next, for a lead: move what it names below one of the three roots, or change the answer (qargi project set, with the owner's words where the answer is gated), then export again

### lead-state-manifest-invalid

- Rule: An import reads a bundle only through a manifest that is a valid document of the kind qargi-lead-state.
- Why: the manifest says what the bundle holds and where each file goes; a bundle without a valid one is untrusted data that names nothing an import may write.
- Exit 1, live.
- Fields: `verb` (verb), `why` (enum:no-bundle,unreadable,too-large,not-json,kind,steps,duplicate,refs,placeholders).
- Message: `{verb}: the bundle's manifest is not valid ({why}); nothing was written`
- Next, for a lead: export the bundle again with qargi lead state export --out DIR on the seat it comes from, and import that one

### lead-state-project-mismatch

- Rule: A bundle is imported only into a repository of the project it was exported from.
- Why: the root commit names the project's history; refs, records and answers of one project imported into another repository would describe work that is not there.
- Exit 1, live.
- Fields: `verb` (verb), `why` (enum:no-repository,root-commit).
- Message: `{verb}: the repository is not one of the bundle's project ({why}); nothing was written`
- Next, for a lead: run the import in a clone of the project (or name it with --repo DIR), one that holds the bundle's root commit

### lead-state-digest-mismatch

- Rule: Every file of a bundle has the length and the sha256 its manifest says.
- Why: a file that differs from the manifest was changed or cut after the export, and an import takes in nothing it cannot verify.
- Exit 1, live.
- Fields: `verb` (verb), `path` (path).
- Message: `{verb}: {path} of the bundle is missing or is not what the manifest says`
- Next, for a lead: copy the whole bundle again from the seat it comes from, or export it again, then import

### lead-state-entry-refused

- Rule: An import takes in only the regular files its manifest lists, each at a place of the closed list of its class, never through a link.
- Why: a bundle is data: a path that leaves its root, a link, a file the manifest does not name or a place no class may write could make an import write where the lead's state does not live.
- Exit 1, live.
- Fields: `verb` (verb), `path` (path), `why` (enum:path,outside-class,link,not-a-file,unlisted,ref,not-json,answer-path).
- Message: `{verb}: {path} is refused ({why}); nothing was written by this step`
- Next, for a lead: export the bundle again on the seat it comes from, and copy it without links; remove a link on the import side's way to the target

### lead-state-conflict

- Rule: An import never writes over what this seat holds: it moves a ref only forward, never under a work tree that has it checked out and never to a commit unrelated to the remote-tracking branch of its name, and it keeps the answers' repo.path.
- Why: a different ref, a stored repo.path that names another repository, or a file that appeared or cannot be read at the target holds work or state of this seat that the import would destroy.
- Exit 1, live.
- Fields: `verb` (verb), `path` (path).
- Message: `{verb}: {path} is there and differs from the bundle's; nothing was written over it`
- Next, for a lead: compare the two, keep the one that is right (move the other aside yourself), then run the import again: it continues where it stopped

### lead-state-secret

- Rule: A bundle of the lead's state holds no secret: the secret scan of its files passes before it is written.
- Why: a bundle is copied to another seat and may be read by whoever holds it; a token or key in a note, a record or the library would travel with it, and a scan that did not run proves nothing.
- Exit 1, live.
- Fields: `verb` (verb), `why` (enum:finding,not-run).
- Message: `{verb}: the secret scan of the bundle did not pass ({why}); nothing was written`
- Next, for a lead: remove the secret from the file the verdict line names (and rotate it), or make the scan run (gitleaks on PATH, every file readable), then export again

### lead-state-bundle-invalid

- Rule: repo.bundle is verified by git, holds exactly the refs the manifest names, and every ref's commit is in the repository before a ref is made.
- Why: unverified objects or refs that differ from the manifest would put commits in the repository that nobody exported.
- Exit 1, live.
- Fields: `verb` (verb), `why` (enum:verify,heads,fetch,commit-absent).
- Message: `{verb}: repo.bundle cannot be taken in ({why}); no ref was made`
- Next, for a lead: fetch the repository from its mirror or remote first (a bundle needs the commits the remote holds), or export the bundle again, then run the import again

### lead-state-library-refused

- Rule: An import takes a bundle's pack library only as qargi import takes an archive's: every pack name unique across the kinds, every pack record and the acceptances readable, the library locked at one published generation.
- Why: a pack name another kind holds, a record or an acceptances file the import cannot read could carry an approval or count where it should not, and a library half replaced would mix two generations.
- Exit 1, live.
- Fields: `verb` (verb), `why` (enum:name-clash,record-invalid,acceptances-invalid,lock).
- Message: `{verb}: the bundle's pack library cannot be taken in ({why}); nothing was written`
- Next, for a lead: read the line above it: remove or rename one of each clashing pair (qargi skill|tool remove NAME), or export the bundle again from a library that is whole, or finish the library's stopped verb, then run the import again

## Class library

### origin-none

- Rule: An update or an origin check needs a pack whose origin can be fetched again.
- Why: a pack that was created here, copied from a local directory or authored from a run has no source to fetch a newer version from, so an update of it has nothing to compare with.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `origin` (enum:created,dir,authored).
- Message: `{verb}: pack {name} has the origin {origin}, which has nothing to fetch again`
- Next, for a lead: change the pack by an edit and a seal; if it does come from a repository, record that with qargi skill update {name} --set-origin URL --ref REF (qargi tool update for a tool); nothing was changed
- Printed at 1 site; the catalogue lists them.

### origin-unconfirmed

- Rule: The origin of a pack is contacted only once the owner confirmed it.
- Why: a record written before origins were recorded, and a record restored from an archive, name a source that nobody confirmed; it is shown as a hint and never contacted, parsed or used as a baseline until --set-origin binds it to a fetched tree.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `origin` (enum:unknown,restored).
- Message: `{verb}: the origin of pack {name} is {origin}, and it is not contacted until it is confirmed`
- Next, for a lead: confirm it with qargi skill update {name} --set-origin URL --ref REF (qargi tool update for a tool): a plan, its token and the owner's words; nothing was fetched
- Printed at 1 site; the catalogue lists them.

### origin-unreachable

- Rule: An origin that does not answer changes nothing and is reported as not known.
- Why: a repository that does not answer gives no commit to compare with or to fetch, so the pack stays as it was approved and its state is not known, never current.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name).
- Message: `{verb}: the origin of pack {name} could not be reached; nothing was changed and its state is not known`
- Next, for a lead: run {verb} again when the origin answers; the pack stays as it was approved
- Printed at 1 site; the catalogue lists them.

### library-drift

- Rule: A pack is updated or delivered only while its content is the content that was approved.
- Why: the content hash of the library copy is what the owner approved; a copy that differs would deliver, or be replaced by, bytes that nobody reviewed.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name).
- Message: `{verb}: pack {name} is not the content that was approved: it changed after its approval`
- Next, for a lead: qargi packs check PROJECT names the pack; seal it to approve the edit (a review, a plan and the owner's words), or put the approved content back, then run {verb} again
- Printed at 1 site; the catalogue lists them.

### library-local-fork

- Rule: An update replaces the local changes of a pack only when told to.
- Why: the approved files differ from the files fetched at the origin, so an update from the origin would drop the local edits; the update lists them and goes on only with --replace-local.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `files` (path-list).
- Message: `{verb}: pack {name} has local changes to {files}`
- Next, for a lead: run {verb} again with --replace-local to replace them with the content of the origin, or keep the pack as it is; nothing was changed
- Printed at 1 site; the catalogue lists them.

### library-unapproved

- Rule: Every delivery of a pack needs a present approval that matches its content.
- Why: a pack with no approval has no reviewed content to compare with, so nothing proves what a runtime would receive; link, check, render, load and the member snapshot all require one.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name).
- Message: `{verb}: pack {name} has no approval`
- Next, for a lead: review it and approve it with qargi skill seal {name} or qargi tool seal {name} (a plan, its token and the owner's words), then run {verb} again
- Printed at 1 site; the catalogue lists them.

## Class marshal

### marshal-feature-unknown

- Rule: A feature the marshal is asked about exists.
- Why: a feature that has neither a branch feature/NAME nor a marshal record is not a feature of the project, so an answer about it would be a guess (most often a typo).
- Exit 1, live.
- Fields: `feature` (name).
- Message: `no feature {feature}: there is no branch feature/{feature} and no marshal record for it`
- Next, for a lead: qargi marshal status --all lists the open features; a new feature is started with the feature start verb

### marshal-feature-held

- Rule: A feature another live lead holds is not changed or taken.
- Why: a lead whose lease is live may still be working on the feature, so a second session on it would overwrite or duplicate that work.
- Exit 1, live.
- Fields: `feature` (name), `lead` (name), `minutes` (count), `ttl` (count).
- Message: `feature {feature} is led by {lead}, whose lease is live ({minutes} min since the last renewal, ttl {ttl} min)`
- Next, for a lead: wait until the lease is stale, or ask the lead to release the feature; with the owner's approval a stale lease is taken over with qargi marshal takeover {feature} --approved WORDS

### marshal-handoff-file

- Rule: A handoff note is written only to a new file outside every repository and the qargi directories, and never by a member.
- Why: a note may hold goals and plans that must not end up in a repository, a note that overwrote a file could destroy the lead's own work, and a member returns its findings in its task output.
- Exit 1, live.
- Fields: none.
- Message: `the handoff note was not written: the file is refused or cannot be made`
- Next, for a lead: name a new file in a scratch directory outside every repository and outside the qargi directories; the sentence after this block says what was wrong with the file

### marshal-refused

- Rule: The marshal answers a call only when its own conditions hold.
- Why: the marshal keeps who leads which feature, and a call whose name, record, switch, identity, clock or repository is not usable would give an answer nobody can rely on.
- Exit 1, live.
- Fields: none.
- Message: `the marshal refused this call: the sentence after this block says why`
- Next, for a lead: read the sentence after this block and fix what it names; qargi marshal status shows the records

### marshal-instance-invalid

- Rule: The instance id of this machine is well formed.
- Why: every shared record names the instance that wrote it, so an id that is not usable would put records under no one or under the wrong one.
- Exit 1, live.
- Fields: none.
- Message: `the instance id of this qargi state is not usable: QARGI_INSTANCE is not a valid id, or the instance file under the state directory (marshal/instance.json) is malformed`
- Next, for a lead: set QARGI_INSTANCE to 32 lowercase hex digits or unset it; for a malformed file remove it yourself (qargi never repairs it): the next verb that writes a record makes a new one

### marshal-instance-moved

- Rule: The instance id of a qargi state belongs to the machine and OS user that made it.
- Why: a copied home or a clone whose machine id changed would make two machines one lead under one instance id.
- Exit 1, live.
- Fields: none.
- Message: `this qargi state was made on another machine (or another OS user): its instance id would make two machines one lead`
- Next, for a lead: remove the instance file under the state directory (marshal/instance.json) yourself; the next verb that writes a record makes a new id; features this copy led are then led by the original machine's id, so take them over with qargi marshal takeover NAME --approved WORDS

### marshal-switch-old

- Rule: A marshal switch is of the shape this release reads.
- Why: a switch written before 0.3.11 names no remote and keeps records in the old places, so a verb that went on from it would read and write the wrong ones.
- Exit 1, live.
- Fields: `project` (label).
- Message: `the marshal switch of {project} was written before 0.3.11`
- Next, for a lead: enable it again on this machine: qargi marshal enable --project {project} [--remote NAME] (a plan, then --approved)

### marshal-remote-absent

- Rule: The remote that keeps the shared marshal records exists in the repository.
- Why: a verb cannot fetch or push the shared records through a remote the repository does not have.
- Exit 1, live.
- Fields: `project` (label), `remote` (name).
- Message: `the repository of {project} has no remote {remote} to keep the shared records on`
- Next, for a lead: add it (git remote add {remote} URL) or name another with qargi marshal enable --project {project} --remote NAME

### marshal-key-old

- Rule: The marshal's signing key names a principal that is not the one of 0.3.10.
- Why: the 0.3.10 default principal names a user and a host, which a shared record no longer carries, so a record signed with it could not be told from another machine's.
- Exit 1, live.
- Fields: `principal` (name), `keyfile` (path).
- Message: `the signing key of this machine ({keyfile}) has the principal {principal}, the default of qargi before 0.3.11 (or no valid principal in its public key comment)`
- Next, for a lead: move {keyfile} and {keyfile}.pub aside yourself, run qargi marshal key init (a plan, then --approved), and add the new line to the signers of each machine of the project

### marshal-remote-unfetched

- Rule: A verb that fetches nothing answers only from records this machine has fetched from the switch's remote.
- Why: a machine that has never fetched the shared records would answer from nothing, and a retry without a fetch never cures it.
- Exit 1, live.
- Fields: `project` (label), `remote` (name).
- Message: `this machine has not fetched the shared records of {project} from {remote} since the marshal was enabled`
- Next, for a lead: run qargi marshal status --project {project} once with the remote reachable, then repeat this call

## Class marshal-remote

### marshal-remote-unreachable

- Rule: A verb that needs the answer of the shared records does not go on from a cache without being told to.
- Why: the answer would come from what this machine fetched last, which may be out of date, and another lead may hold the feature on the remote.
- Exit 3, live.
- Fields: `feature` (name).
- Message: `the remote of the shared marshal records could not be asked (feature: {feature}), so nothing was changed and the answer is not known`
- Next, for a lead: try again when the remote is reachable; if you know no other lead holds the feature, go on without the remote with --assume-unreachable-ok (audited as marshal:unreachable-ok)

## Class methodology

### methodology-no-flow

- Rule: A verb of the git-flow shape runs only on a project whose methodology has that flow.
- Why: the feature, release and hotfix verbs, and the others that need develop and master, cut and merge branches a plain methodology does not have, so on such a project they would act on branches that are not there; a methodology whose flow cannot be read is not run as git-flow either, because that would be a guess.
- Exit 2, live.
- Fields: `verb` (verb), `methodology` (label).
- Message: `{verb} is refused: the project follows the {methodology} methodology, which has no feature, release or hotfix flow (its flow is plain, or cannot be read: qargi methodology check)`
- Next, for a lead: work goes on a branch cut from the project's one long-lived branch: qargi local prepare, run and verify with --base BRANCH, qargi review check, save, apply, done and merge, qargi local close and clean, and qargi backlog; the feature, release and hotfix verbs belong to a methodology of the git-flow shape

## Class owner-context

### prefs-terminal

- Rule: A rule that makes qargi ask less is stored at the owner's own terminal.
- Why: a session that could store it would decide itself what it is asked for; qargi prefs looks for a terminal and for a session among the processes above it, and what it cannot tell counts as a session.
- Exit 2, live.
- Fields: `cause` (enum:no-terminal,session,unknown).
- Message: `this change can make qargi ask less, or puts questions to the owner, and this is not the owner's own terminal ({cause})`
- Next, for a lead: the owner runs the command below in a terminal that no session started; a change that asks more, or is about style, needs none
- Printed at 1 site; the catalogue lists them.

### sign-context

- Rule: The owner signs at their own terminal, never in a member run, a nested call or a coordinator session.
- Why: an owner key signs what qargi must not do alone; a run that is not the owner's own session cannot sign; the signing verb refuses it itself (not a member's guard), and it exits 2, as a guard's deny does.
- Exit 2, live.
- Fields: none.
- Message: `a member run, a nested call or a coordinator session cannot sign with an owner key`
- Next, for a lead: run the verb yourself, at your own terminal, outside qargi's runs
- Printed at 1 site; the catalogue lists them.

## Class owner-signature

### signers-missing

- Rule: The owner signers file exists at one of its two fixed places.
- Why: the owner's signatures are verified only against that file; without it there is no key to accept, and no answer or variable names another place.
- Exit 1, live.
- Fields: none.
- Message: `there is no owner signers file`
- Next, for a lead: install the file at /etc/qargi/owner_signers (with sudo), or at owner_signers in the qargi home on a host without it; docs/reference/owner-signers.md has the format
- Printed at 2 sites; the catalogue lists them.

### signers-unsafe

- Rule: The owner signers file and every directory above it are owned by root or this user and cannot be written by group or others.
- Why: a file that others can rewrite would let them list a key as the owner's; the place and its protection are what make the list the owner's.
- Exit 1, live.
- Fields: none.
- Message: `the owner signers file or a directory above it is not safe to read`
- Next, for a lead: make the file a regular file with one link, owned by root (or by this user for the home file), not writable by group or others, in directories that are the same
- Printed at 2 sites; the catalogue lists them.

### signers-grammar

- Rule: Every line of the owner signers file follows the grammar of the file.
- Why: a line read loosely (a pattern, a certificate authority, an option qargi does not know, a key listed twice) could accept more keys than the owner meant, so one broken line refuses the whole file.
- Exit 1, live.
- Fields: none.
- Message: `a line of the owner signers file breaks the grammar`
- Next, for a lead: fix the line the message names (docs/reference/owner-signers.md has the grammar), then run the verb again
- Printed at 2 sites; the catalogue lists them.

### signers-not-distinct

- Rule: An owner key is never also a key of an automated signer.
- Why: the marshal, the gate and the render signers sign without a person; a key they share with the owner would let a machine pass for the owner.
- Exit 1, live.
- Fields: none.
- Message: `an owner key is also the key of an automated signer`
- Next, for a lead: remove the key from the owner signers file, or give the automated signer another key, then run the verb again
- Printed at 3 sites; the catalogue lists them.

### sig-armor

- Rule: A signature is ASCII text with LF line ends, in a fixed size, in the armour of an SSH signature.
- Why: the signature is read before anything is verified; text that is not in the one armour qargi reads is refused rather than interpreted.
- Exit 1, live.
- Fields: none.
- Message: `the signature is not in the armour of an SSH signature`
- Next, for a lead: sign again with qargi (ssh-keygen -Y sign writes the armour); do not edit the signature
- Printed at 1 site; the catalogue lists them.

### sig-malformed

- Rule: A signature is exactly the SSHSIG wire format and uses the whole of its bytes.
- Why: the bytes are parsed by qargi before ssh-keygen sees them; one that has trailing bytes, a wrong length or a part of another shape could be read differently by two parsers.
- Exit 1, live.
- Fields: none.
- Message: `the signature is not well formed`
- Next, for a lead: sign again with qargi; the reason names the part that is wrong
- Printed at 1 site; the catalogue lists them.

### sig-kind

- Rule: An owner signature is made by a key of an owner type.
- Why: a certificate or a WebAuthn signature carries more than a key (a certificate authority, an origin); only sk-ssh-ed25519, sk-ecdsa-sha2-nistp256 and ssh-ed25519 are accepted.
- Exit 1, live.
- Fields: none.
- Message: `the key is not of an owner key type`
- Next, for a lead: sign with a security key of type sk-ssh-ed25519@openssh.com or sk-ecdsa-sha2-nistp256@openssh.com, or a software ssh-ed25519 key
- Printed at 1 site; the catalogue lists them.

### sig-mismatch

- Rule: The algorithm of a signature is the type of its key.
- Why: a signature whose algorithm is another than its key's would be checked by one tool as one thing and read by qargi as another.
- Exit 1, live.
- Fields: none.
- Message: `the signature algorithm is not the type of its key`
- Next, for a lead: sign again with the owner key; do not rewrite a signature
- Printed at 1 site; the catalogue lists them.

### sig-namespace

- Rule: A signature is made in the namespace the check asks for, and the key is listed for it.
- Why: a signature made for one use (a tag, a file, a grant) must not be accepted for another; the namespace is part of what the key signed.
- Exit 1, live.
- Fields: none.
- Message: `the signature is in another namespace than the one asked for, or the key is not listed for it`
- Next, for a lead: sign in the right namespace, or list the key for it in the owner signers file (docs/reference/owner-signers.md)
- Printed at 1 site; the catalogue lists them.

### sig-reserved

- Rule: The namespace git is used only for signed tag and commit objects.
- Why: a file signature that is valid as a tag would let a signed file pass for a signed release; release files have a namespace of their own.
- Exit 1, live.
- Fields: none.
- Message: `the namespace git is reserved for tag and commit objects`
- Next, for a lead: sign files in the namespace qargi-release-file/1 (qargi release sign does)
- Printed at 1 site; the catalogue lists them.

### sig-type

- Rule: A key type signs only the namespaces whose row admits it.
- Why: a grant needs a security key: a software key, which shows no touch, never signs one.
- Exit 1, live.
- Fields: none.
- Message: `this type of key does not sign in this namespace`
- Next, for a lead: sign with a security key of type sk-ssh-ed25519@openssh.com or sk-ecdsa-sha2-nistp256@openssh.com
- Printed at 1 site; the catalogue lists them.

### sig-principal

- Rule: The owner signers file lists a key for the project's owner principal.
- Why: a signature counts only for the principal the project's answer owner.principal names; a file that lists nobody by that name accepts nothing.
- Exit 1, live.
- Fields: none.
- Message: `the owner signers file lists no key for the owner principal`
- Next, for a lead: list the owner's keys under the principal of owner.principal, or set the answer to the principal the file uses (docs/reference/owner-signers.md)
- Printed at 1 site; the catalogue lists them.

### sig-key

- Rule: The key of a signature is listed for the principal and the namespace.
- Why: a key that is not in the file now is not the owner's now: removing a line retires the key, whatever it signed before.
- Exit 1, live.
- Fields: none.
- Message: `the key is not listed in the owner signers file (currently unlisted)`
- Next, for a lead: list the key (with sudo), or sign with a key that is listed; the tag of a retired key stays recognised by release status through the owner receipt of the release
- Printed at 1 site; the catalogue lists them.

### sig-expired

- Rule: The line of the key in the owner signers file has not passed its valid-before date.
- Why: valid-before ends a line at 00:00:00 UTC of its day; a signature checked after that is not the owner's.
- Exit 1, live.
- Fields: none.
- Message: `the line of the key is past its valid-before date`
- Next, for a lead: renew the line (with sudo) or sign with a key whose line is valid
- Printed at 1 site; the catalogue lists them.

### sig-application

- Rule: A security key's application is the one the project's owner answer names.
- Why: owner.application and owner.grant_application say which credential of the owner's keys counts; a key made for another application is another credential.
- Exit 1, live.
- Fields: none.
- Message: `the application of the security key is not the one the project names`
- Next, for a lead: use the key made for the application named by owner.application (or owner.grant_application for grants), or change the answer (a plan token and the owner's words)
- Printed at 1 site; the catalogue lists them.

### sig-invalid

- Rule: ssh-keygen verifies the signature against the same signers at the same time.
- Why: qargi checks a signature itself and then has the system key tool authenticate the same bytes: one that fails is not a signature of what was asked for.
- Exit 1, live.
- Fields: none.
- Message: `ssh-keygen does not verify the signature`
- Next, for a lead: sign again over the exact bytes; the reason is ssh-keygen's own
- Printed at 1 site; the catalogue lists them.

### sig-tool-key

- Rule: The key ssh-keygen names as the one it verified with is the key the signature carries.
- Why: the receipt reports the key qargi's own parser read; a key tool that verifies with another key (another listed key of the same principal) would make the receipt name a key that did not sign.
- Exit 1, live.
- Fields: none.
- Message: `ssh-keygen verified the signature with another key than the one the signature carries`
- Next, for a lead: check the system ssh-keygen (qargi doctor, owner-sk) and the owner signers file; sign again with the listed key
- Printed at 1 site; the catalogue lists them.

### sig-flags

- Rule: A security key's signature reports the touch and the PIN its namespace needs.
- Why: OpenSSH does not enforce the flags of an SSHSIG, so qargi reads them from the signed bytes: a tag or a release file needs the touch and the PIN, a grant the touch.
- Exit 1, live.
- Fields: none.
- Message: `the security key did not report the touch or the PIN that the namespace needs`
- Next, for a lead: sign again and touch the key and give its PIN when asked; a key made without a PIN cannot sign a release
- Printed at 1 site; the catalogue lists them.

### sign-request-none

- Rule: A signature is taken in only for an open request that qargi wrote.
- Why: the signature is checked against the payload qargi recorded when it wrote the request; with no request recorded there is nothing it could be a signature of.
- Exit 1, live.
- Fields: none.
- Message: `the release has no signature request, so the signature has nothing to answer`
- Next, for a lead: write the request first (qargi release sign-tag VERSION --request, or qargi release sign VERSION --request), sign what it wrote on the signing machine, then give the signature
- Printed at 1 site; the catalogue lists them.

### sign-request-expired

- Rule: A signature request is open for 72 hours.
- Why: a request is the owner's one look at one payload; a signature that arrives long after it was asked for answers a state that may be gone, and a clock that is ahead of the host's would stretch the time.
- Exit 1, live.
- Fields: none.
- Message: `the request has expired`
- Next, for a lead: write a new request (--request; sign-tag also takes --renew) and sign what it wrote; a signature of the old one is not used
- Printed at 1 site; the catalogue lists them.

### sign-request-stale

- Rule: A signature is taken in only when nothing moved since the request.
- Why: the owner signed a payload for the release as it was then: the tag's merges and branches, or the tag object and every listed file; if any of it changed, the signature is of something else and is not used.
- Exit 1, live.
- Fields: none.
- Message: `the release is not as it was when the request was written`
- Next, for a lead: write a new request (--request) and sign what it wrote; the reason names what moved
- Printed at 1 site; the catalogue lists them.

### sign-request-mismatch

- Rule: The payload rebuilt from the record is the payload that was requested.
- Why: the request is rebuilt from qargi's record when the signature is taken in; a record that was altered would give a payload other than the one the owner was shown.
- Exit 1, live.
- Fields: none.
- Message: `the payload rebuilt from the record is not the one requested`
- Next, for a lead: do not edit the record or the request files; write a new request (--request, with --renew for sign-tag) and sign again
- Printed at 1 site; the catalogue lists them.

### sign-request-used

- Rule: A request is used once.
- Why: a signature taken in for a request is bound to it; another signature, or the same request used after the finish moved on, would sign what the record no longer holds.
- Exit 1, live.
- Fields: none.
- Message: `the request was used already, by this signature or by another`
- Next, for a lead: nothing was changed; run the verb that comes next (release finish, publish), or write a new request for a release that needs signing again
- Printed at 1 site; the catalogue lists them.

### sign-on-host-off

- Rule: A project whose owner.signing is request signs only on the owner's signing machine.
- Why: the owner answer owner.signing request is the project's off switch for signing with a key on the host that prepares the release: a hardware key plugged into the host has its PIN typed there, which the request flow exists to avoid; the refusal comes before any key file, terminal or tool is touched, and a request (--request) and a signature made elsewhere (--signature FILE) are not affected.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `{verb} does not sign with a key on this host: owner.signing is request for this project`
- Next, for a lead: write the request (--request), have the owner sign it on their signing machine, then give the signature (--signature FILE); to sign with a key here, the owner unsets owner.signing (qargi project unset PROJECT owner.signing: a plan token and the owner's words)
- Printed at 1 site; the catalogue lists them.

### keygen-missing

- Rule: A system ssh-keygen exists at one of its fixed paths.
- Why: the key tool is taken from a fixed list of system paths, never from PATH, so that no one can put a substitute in front of it.
- Exit 1, live.
- Fields: none.
- Message: `no ssh-keygen was found at its fixed system paths`
- Next, for a lead: install OpenSSH so that /usr/bin/ssh-keygen exists
- Printed at 2 sites; the catalogue lists them.

### keygen-unsafe

- Rule: The system ssh-keygen and every directory to it are owned by root and cannot be written by group or others.
- Why: a key tool that this user or others can replace could accept any signature; the first path that exists is judged and there is no fallback.
- Exit 1, live.
- Fields: none.
- Message: `the system ssh-keygen is not safe to use`
- Next, for a lead: make the file and its directories root's and not writable by group or others
- Printed at 2 sites; the catalogue lists them.

### git-missing

- Rule: A system git exists at one of its fixed paths.
- Why: the git that reads a tag or a commit to be verified is taken from a fixed list of system paths, never from PATH.
- Exit 1, live.
- Fields: none.
- Message: `no git was found at its fixed system paths`
- Next, for a lead: install git so that /usr/bin/git exists
- Printed at 1 site; the catalogue lists them.

### git-unsafe

- Rule: The system git and every directory to it are owned by root and cannot be written by group or others.
- Why: a git that this user or others can replace could return any bytes for an object id; the first path that exists is judged and there is no fallback.
- Exit 1, live.
- Fields: none.
- Message: `the system git is not safe to use`
- Next, for a lead: make the file and its directories root's and not writable by group or others
- Printed at 1 site; the catalogue lists them.

### sign-checkout

- Rule: Owner signing runs only from the installed tool.
- Why: a checkout can be changed by the work under test; the code that shows what is signed and runs the signing is the installed code.
- Exit 1, live.
- Fields: none.
- Message: `the code runs from a checkout, or no installed tool root is recorded`
- Next, for a lead: install qargi with install.sh --user and run the verb from the installed tool
- Printed at 1 site; the catalogue lists them.

### sign-terminal

- Rule: Owner signing has a terminal on standard input.
- Why: the device's touch and PIN, or the passphrase, are asked by ssh-keygen on the owner's own terminal; there is no other way to ask.
- Exit 1, live.
- Fields: none.
- Message: `standard input is not a terminal`
- Next, for a lead: run the verb at your own terminal
- Printed at 1 site; the catalogue lists them.

### sign-payload

- Rule: Owner signing shows what it signs, from the bytes, and signs only a payload it can describe.
- Why: the owner is asked to sign what the display says; a payload qargi cannot describe would be signed unseen.
- Exit 1, live.
- Fields: none.
- Message: `the payload to sign is not one qargi can describe`
- Next, for a lead: this is a defect of the caller, not of the owner's input: report it
- Printed at 1 site; the catalogue lists them.

### sign-failed

- Rule: ssh-keygen signs, in time, and writes one regular file.
- Why: a signature that was not made, or was made late or elsewhere, is not returned; nothing is recorded.
- Exit 1, live.
- Fields: none.
- Message: `ssh-keygen did not sign`
- Next, for a lead: run the verb again; the reason is ssh-keygen's (the key, the PIN, the touch, the time)
- Printed at 1 site; the catalogue lists them.

### owner-key

- Rule: The key file is an OpenSSH private key of an owner type, listed live for the owner.
- Why: signing with a file that is not the owner's key (another type, another principal, an automated key) would produce a signature that no check accepts, or one that should not exist.
- Exit 1, live.
- Fields: none.
- Message: `the key file is not an owner key that the signers file lists`
- Next, for a lead: give --key the handle file of a listed owner key; qargi owner signers status shows what is listed
- Printed at 1 site; the catalogue lists them.

### owner-key-unprotected

- Rule: A software owner key is passphrase-encrypted, mode 0600 and outside every repository and qargi directory.
- Why: a software key has no device; its passphrase and its place are all that keep another process from signing with it.
- Exit 1, live.
- Fields: none.
- Message: `the software owner key is not protected`
- Next, for a lead: encrypt it with a passphrase, make it 0600 with one link, and keep it outside the repositories, the run directories and qargi's own directories
- Printed at 1 site; the catalogue lists them.

### object-read

- Rule: Git reads the object, in time and within bounds.
- Why: the object to verify is read through a fixed system git from a private directory with replacement objects off; a read that fails or runs over is not a verification.
- Exit 1, live.
- Fields: none.
- Message: `git could not read the object`
- Next, for a lead: look at the repository and the id, then run the verb again
- Printed at 1 site; the catalogue lists them.

### object-id

- Rule: The object id is a full id, and the bytes read hash to it.
- Why: an abbreviation, a ref or a name could mean another object later; the id is recomputed from the bytes, so a replaced, altered or foreign object does not pass.
- Exit 1, live.
- Fields: none.
- Message: `the id is not a full object id of this repository, or the bytes git read are not that object`
- Next, for a lead: give the full id of the object; a substituted object is not accepted
- Printed at 1 site; the catalogue lists them.

### object-grafts

- Rule: The repository has no grafts file that rewrites its history.
- Why: a graft changes the parents git reports, so the history that was verified would not be the history that is there.
- Exit 1, live.
- Fields: none.
- Message: `the repository has a grafts file`
- Next, for a lead: remove the grafts file (git's info/grafts) or verify another clone
- Printed at 1 site; the catalogue lists them.

### object-type

- Rule: A release tag is an annotated tag object, and the bootstrap is a commit.
- Why: a lightweight tag is a name for a commit and carries no signature to verify.
- Exit 1, live.
- Fields: none.
- Message: `the object is not of the type asked for`
- Next, for a lead: make the annotated tag with qargi release sign-tag
- Printed at 1 site; the catalogue lists them.

### object-shape

- Rule: A tag object has the header qargi expects, in that order.
- Why: the payload that is signed is every byte before the signature, so a header with other lines or another order could hide what was signed.
- Exit 1, live.
- Fields: none.
- Message: `the tag object is not of the exact shape of a signed release tag`
- Next, for a lead: make the tag with qargi release sign-tag
- Printed at 1 site; the catalogue lists them.

### object-target

- Rule: The tag is of type commit and names the commit it was asked for.
- Why: a signature on a tag of another commit says nothing of the release's commit.
- Exit 1, live.
- Fields: none.
- Message: `the tag points at another object than the release's commit`
- Next, for a lead: look at the tag (git show TAG), then make the tag with qargi release sign-tag on the commit the release names
- Printed at 1 site; the catalogue lists them.

### object-tag-name

- Rule: The tag is named as the release.
- Why: a signed tag of another name is another release's tag.
- Exit 1, live.
- Fields: none.
- Message: `the tag is named something else than the release`
- Next, for a lead: look at the tag (git show TAG), then make the tag with qargi release sign-tag
- Printed at 1 site; the catalogue lists them.

### object-sig

- Rule: A signed Git object holds exactly one SSH signature, the last bytes of the object.
- Why: the payload is every byte before the signature block; more than one block, or one that is not last or not an SSH signature, leaves bytes that were not signed.
- Exit 1, live.
- Fields: none.
- Message: `the object has no signature, more than one, or one that is not an SSH signature`
- Next, for a lead: make the tag with qargi release sign-tag
- Printed at 1 site; the catalogue lists them.

### object-trust

- Rule: The signers, the principal, the application, the key tool and git lie outside the repository being verified.
- Why: inputs that the repository can change would let the thing under test decide how it is judged.
- Exit 1, live.
- Fields: none.
- Message: `a trust input lies inside the repository being verified`
- Next, for a lead: keep the signers file, the key tool and git outside the repository and its work tree
- Printed at 1 site; the catalogue lists them.

## Class packs

### skill-meta-invalid

- Rule: The front matter of a skill is the portable subset that the one strict reader reads.
- Why: two readers that disagree let a value reach a runtime that the review never saw; the portable subset reads the same everywhere, so a value a full reader would type, a duplicate key, a tab or an unclosed block fails with its file and line, and approved bytes are never rewritten by a check.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `file` (path), `line` (count), `rule` (label).
- Message: `{verb}: the front matter of skill {name} breaks {rule} at {file} line {line}`
- Next, for a lead: fix the front matter (quote a value that holds ': ' or that a full reader would type), check it with qargi skill lint DIR --name {name}, then seal the pack
- Printed at 1 site; the catalogue lists them.

### skill-md-nested

- Rule: A skill pack holds one SKILL.md, the one at its top folder.
- Why: a client lists a SKILL.md below a skill's top folder as a skill of its own, so a member would be shown a skill that no qargi list names: the approval hash covers its bytes, but its name is never shown for review; the file name is matched in any letter case, as a case-insensitive file system or client opens it.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `paths` (path-list).
- Message: `{verb}: skill pack {name} holds a SKILL.md below its top folder: {paths}`
- Next, for a lead: remove or rename each SKILL.md the review lists where the pack is made (a nested skill is a pack of its own: import it separately), then import or seal the pack again
- Printed at 1 site; the catalogue lists them.

### medium-invalid

- Rule: A medium pack is the format its one validator reads, and nothing more.
- Why: a field the validator does not know is a promise nobody checks; a pack that names a credential, sets its own cap or accepts its own output would take a decision that is the owner's, and a judge without anchors gives scores nobody has proved.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `file` (path), `rule` (label).
- Message: `{verb}: the medium pack {name} breaks {rule} in {file}`
- Next, for a lead: read the findings with qargi medium lint DIR --name {name} (or qargi medium show {name}), fix the pack where it is made, then seed or seal it again
- Printed at 1 site; the catalogue lists them.

### generator-invalid

- Rule: A generator pack is the format its one validator reads, and nothing more.
- Why: a field the validator does not know is a promise nobody checks; a pack that holds a credential, sets its own cap or accepts its own output would take a decision that is the owner's or the lead's, and a price or a rights decision that its sources do not support would be believed.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `file` (path), `rule` (label).
- Message: `{verb}: the generator pack {name} breaks {rule} in {file}`
- Next, for a lead: read the findings with qargi generator lint DIR --name {name} (or qargi generator show {name}), fix the pack where it is made, then seed it again
- Printed at 1 site; the catalogue lists them.

### medium-unapproved

- Rule: A medium's checks run only from content its approval covers.
- Why: a check is code or data the owner approved by its content hash; content that moved since, or that was never approved, runs nothing, as a drifted skill reaches no agent.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `approval` (enum:unapproved,drift).
- Message: `{verb}: the medium pack {name} is {approval}: its content is not the content its record approves; nothing was run`
- Next, for a lead: see what changed with qargi medium show {name}; a shipped medium comes back with qargi packs seed (a plan, then the owner's go-ahead)
- Printed at 1 site; the catalogue lists them.

### medium-member-exec

- Rule: A member's run checks no medium that declares an executable check.
- Why: a member's run reads the library of a configuration the member can choose and fill, so the record that approves a pack there vouches for itself; an executable check is code, and only the lead's own library may say which code is approved.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name).
- Message: `{verb}: the medium pack {name} declares an executable check, and a member's run checks no such medium; nothing was run`
- Next, for a lead: a member reports the spec file in its task output; the lead checks it from its own session, where qargi medium check {name} SPEC_FILE reads the lead's library
- Printed at 1 site; the catalogue lists them.

### medium-judge-answer

- Rule: A judge's answer is one JSON document of the closed schema, quoting only its items.
- Why: a judge is advice, and only an answer qargi can read whole counts: free text is never a verdict, a field outside the schema is a promise nobody checks, and a quote that is not in its item is evidence the judge made up.
- Exit 1, live.
- Fields: `verb` (verb), `run` (name), `rule` (label).
- Message: `{verb}: the judge's answer in run {run} breaks {rule}; nothing was recorded`
- Next, for a lead: read the line above the refusal for what broke the rule; prepare the judge again with qargi medium judge (a new run) rather than edit the answer
- Printed at 1 site; the catalogue lists them.

### medium-egress

- Rule: A judge receives only the fields the medium lets reach a hosted judge.
- Why: a judge's brief holds the whole candidate, and the runtime a judge runs on sends it to a hosted model; the medium's egress declaration is what the owner approved to leave the machine, so a field outside egress.judge is never sent, and a field cut out silently would be judged on a text nobody wrote.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `field` (path).
- Message: `{verb}: the candidate holds {field}, a field the medium {name} does not let reach a hosted judge (egress.judge); nothing was prepared`
- Next, for a lead: keep the field out of the spec, or add it to egress.judge in the medium pack, which needs the owner's approval of the new content (qargi medium show {name} lists what a judge may receive)
- Printed at 1 site; the catalogue lists them.

### medium-unknown

- Rule: A task names a medium that is in the lead's library.
- Why: a task block that names a medium nobody approved would hand a member a spec format and checks the lead cannot run; the medium is read from the lead's own library, by its name, before anything is made.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name).
- Message: `{verb}: no medium {name} in the library; nothing was made`
- Next, for a lead: see the media of the library with qargi medium list; a shipped medium comes with qargi packs seed (a plan, then the owner's go-ahead)
- Printed at 1 site; the catalogue lists them.

### medium-role

- Rule: A medium is produced only by the roles its pack names.
- Why: a medium's pack says which roles produce it (produce.roles), as the skills the role needs and the checks that follow are made for them; a task of another role would hand a member a spec it was not built for.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `role` (label), `roles` (label-list).
- Message: `{verb}: the medium {name} is produced by the roles {roles}, not by {role}; nothing was made`
- Next, for a lead: prepare the task with one of those roles (--role), or with another medium; qargi medium show {name} lists what it produces
- Printed at 1 site; the catalogue lists them.

### medium-mode

- Rule: A task takes a medium only by a mode this build has.
- Why: mode patch (the spec as text, through the unchanged chain) is built; mode render, a render on the lead's side with a meter and a cap, is a later stage, and a task block cannot promise what no verb does yet.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `mode` (label).
- Message: `{verb}: the medium {name} is made by mode {mode}, which is not built yet (only mode patch is); nothing was made`
- Next, for a lead: use a medium of mode patch (qargi medium list shows each medium's mode); a render comes in a later stage
- Printed at 1 site; the catalogue lists them.

### tool-unlisted-unattended

- Rule: A tool of a pack the owner did not create has a recorded listing before its policy is always_allow or auto.
- Why: an unattended policy lets a model call the tools a server offers without asking, which is safe only for a listing somebody has seen; without a recorded listing the tool stays always_ask.
- Exit 1, live.
- Fields: `verb` (verb), `name` (name), `tool` (name).
- Message: `{verb}: tool {tool} of pack {name} has no recorded listing and a policy of always_allow or auto`
- Next, for a lead: record the listing with qargi tool seal {name} --tool-list FILE (its review shows the tools), or set the policy to always_ask
- Printed at 1 site; the catalogue lists them.

## Class path-lookup

### task-check-path

- Rule: A task check is run with a PATH that names no directory of the task.
- Why: an executable of the task with the name of the shell or of a tool would be run in its place and could give the verdict.
- Exit 2, live.
- Fields: `verb` (verb).
- Message: `{verb}: PATH has an entry in which a file of the task could be found as a command; nothing was changed or run`
- Next, for a lead: call it with a PATH of absolute directories outside the repository, the runs and /proc, for example PATH=/usr/bin:/bin, or set PATH in the sandbox profile of the project (docs/flow/task-check.md)

## Class plan

### plan-missing

- Rule: A token covers the plan the person saw.
- Why: an apply with no token has no plan that anybody was shown.
- Exit 1, live.
- Fields: `verb` (verb), `token` (token), `context` (enum:lead,host).
- Message: `the plan changed or --plan is missing: {verb} was given no --plan`
- Next, for a lead: run {verb} without --plan, show the plan to the user, then apply exactly that with --plan {token}
- Next, in the owner's own session (`host`): plan again with qargi host {verb}, show it, then apply exactly that with --plan {token}: a token from a lead's plan never matches (R77)

### plan-stale

- Rule: A token covers the plan the person saw.
- Why: what the plan hashed changed after it was shown.
- Exit 1, live.
- Fields: `verb` (verb), `moved` (label-list), `token` (token), `context` (enum:lead,host).
- Message: `the plan changed or --plan is missing: the plan of {verb} is no longer the one shown (moved: {moved})`
- Next, for a lead: run {verb} without --plan, show the new plan, then apply exactly that with --plan {token}
- Next, in the owner's own session (`host`): plan again with qargi host {verb}, show the new plan, then apply exactly that with --plan {token}: a token from a lead's plan never matches (R77)

### plan-unknown

- Rule: qargi plan show answers for a plan that this build kept a record of.
- Why: a plan that was never kept, was pruned after seven days, was made before the records had a schema, or belongs to a verb that keeps none has nothing to show, and a guess would put words in front of an approver that nobody hashed.
- Exit 1, live.
- Fields: `given` (name), `context` (enum:lead,host).
- Message: `no stored plan has the token {given}`
- Next, for a lead: plan again with the verb, which keeps its plan, then show it with qargi plan show TOKEN
- Next, in the owner's own session (`host`): plan again with qargi host and the verb, which keeps its plan, then show it with qargi host plan show TOKEN

### plan-expired

- Rule: A stored plan is shown for the seven days it is kept.
- Why: a plan shown long after it was made may no longer say what the verb would do, so show says that it is past its days instead of presenting it as current.
- Exit 1, live.
- Fields: `token` (token), `context` (enum:lead,host).
- Message: `the stored plan {token} is past its seven days`
- Next, for a lead: plan again with the verb: a plan that has not changed has the same token and is kept again for seven days
- Next, in the owner's own session (`host`): plan again with qargi host and the verb: a plan that has not changed has the same token and is kept again for seven days

### plan-record-invalid

- Rule: A stored plan is shown only when its file is whole.
- Why: the file lies in the state of the owner, and a plan that is shown must have the lines that were hashed (the hash binds the lines only, not the verb, the target, the labels or the times, which are checked for their form): a link, a file of the wrong kind or mode, one that cannot be read, damaged JSON, a schema this build does not know or lines that no longer hash to the token are not shown.
- Exit 1, live.
- Fields: `token` (token), `problem` (label), `context` (enum:lead,host).
- Message: `the stored plan {token} cannot be trusted ({problem}) and is not shown`
- Next, for a lead: plan again with the verb, which writes the record anew, and check who changed the plans directory of the state if it happens again
- Next, in the owner's own session (`host`): plan again with qargi host and the verb, which writes the record anew, and check who changed the plans directory of the state if it happens again

## Class project-remove

### project-remove-unknown

- Rule: qargi project remove, set, unset and id name a project with stored answers.
- Why: a name that has no answers has nothing to remove, change or read, and a misspelt name must not look like a removal; a project that a removal took away while the verb waited on the lock of the answers does not come back.
- Exit 2, live.
- Fields: `verb` (verb), `name` (name).
- Message: `{verb} is refused: no project named {name} has stored answers`
- Next, for a lead: see the stored projects with qargi project list

### project-remove-feature

- Rule: A project with an open feature is not removed.
- Why: an open feature is work the project's answers are still needed to finish, verify and merge.
- Exit 2, live.
- Fields: `name` (label), `features` (name-list).
- Message: `project remove is refused: {name} has open feature(s): {features}`
- Next, for a lead: finish each open feature with qargi feature finish FEATURE (qargi feature list shows them), then run project remove again

### project-remove-run

- Rule: A project with an open run is not removed.
- Why: an open run holds patches that are not taken in, and verifying, applying or cleaning it reads the project's answers.
- Exit 2, live.
- Fields: `name` (label), `runs` (path-list).
- Message: `project remove is refused: {name} has open run(s): {runs}`
- Next, for a lead: close each run: qargi local clean RUN once its work is merged (qargi local list shows the runs), then run project remove again

### project-remove-lease

- Rule: A project with a live marshal lease is not removed.
- Why: another session may be leading the feature; removing the project's answers under it would strand that lead.
- Exit 2, live.
- Fields: `name` (label), `features` (name-list).
- Message: `project remove is refused: {name} has a live marshal lease on {features}`
- Next, for a lead: if this session leads the feature, give the lease up with qargi marshal release FEATURE --project NAME --note "why" (the note is what the next lead must know); another lead's lease is released from that lead's session or waited out (it lapses when its lead has not renewed it for marshal.lease_minutes), then run project remove again

### project-remove-release

- Rule: A project with an open release cut is not removed.
- Why: an open cut is an approved release that has not finished; its steps read the project's answers.
- Exit 2, live.
- Fields: `name` (label), `versions` (name-list).
- Message: `project remove is refused: {name} has an open release cut: {versions}`
- Next, for a lead: finish the release with qargi release finish VERSION --project NAME, then run project remove again

### project-remove-linked

- Rule: A project whose work tree is linked is not removed.
- Why: the links in a work tree point into qargi's render, and qargi project unlink needs the project's answers to take them away.
- Exit 2, live.
- Fields: `name` (label), `trees` (path-list).
- Message: `project remove is refused: {name} is linked in {trees}`
- Next, for a lead: run qargi project unlink NAME inside each linked work tree, then run project remove again

### project-remove-cloud

- Rule: A project bound to a cloud workspace is not removed.
- Why: the binding is how every cloud call of the project reaches its workspace; it is removed on purpose, not with the answers.
- Exit 2, live.
- Fields: `name` (label).
- Message: `project remove is refused: {name} is bound to a cloud workspace`
- Next, for a lead: remove the binding with qargi cloud unset NAME, then run project remove again

### project-remove-instances

- Rule: A project with registered instances is not removed.
- Why: an instance is a cloud agent or a local agent file that is named after the project and that dispatch looks up through it.
- Exit 2, live.
- Fields: `name` (label), `instances` (name-list).
- Message: `project remove is refused: {name} has registered instance(s): {instances}`
- Next, for a lead: remove each registry entry with qargi instances remove INSTANCE (qargi instances list shows them), then run project remove again

### project-remove-unreadable

- Rule: A project is not removed while something that could hold it back cannot be read.
- Why: a source that exists and cannot be read may name a feature, run, lease, cut, work tree or instance of the project, so a removal over it would be a guess.
- Exit 2, live.
- Fields: `name` (label), `what` (name-list), `fix` (name-list).
- Message: `project remove is refused: {name} cannot be checked, because it could not be read: {what}`
- Next, for a lead: fix it, one item at a time: {fix}; then run project remove again

## Class project-rule

### render-answer-unapproved

- Rule: A change of render.owner or render.broker takes a plan token and the owner's words.
- Why: render.owner is the key whose envelopes authorize spend, and render.broker the key every receipt is signed by and the program the lead's render gate runs: a change of either decides who may spend and what runs.
- Exit 1, live.
- Fields: none.
- Message: `the change of render.owner or render.broker has no plan token and owner's words that cover it`
- Next, for a lead: show the plan to the owner, then apply with qargi project set PROJECT PATH VALUE --plan TOKEN --approved and the owner's own words
- Printed at 3 sites; the catalogue lists them.

### project-id-change

- Rule: The id of a project is made once by qargi and no verb changes it.
- Why: the id tells one stored project from another and from a later project of the same name: an id that could be set, replaced or copied from another project's answers would make two projects one, or one project two.
- Exit 1, live.
- Fields: `name` (label), `why` (enum:differs-from-stored,none-stored,set-or-unset,not-an-id).
- Message: `the id of project {name} is not changed or supplied from outside: nothing is stored ({why})`
- Next, for a lead: take id out of the file or the path: qargi project id {name} prints the stored id, and makes it when the project has none; to start the project over with another id, qargi project remove {name} and store it again

### project-id-taken

- Rule: No two projects of one machine hold the same id.
- Why: an id names one project: an import that gave a second project the id of another would make the two the same project to everything that keys on it.
- Exit 1, live.
- Fields: `name` (label), `holder` (label).
- Message: `the answers of project {name} in the archive carry an id that the project {holder} already holds: nothing is imported`
- Next, for a lead: leave {name} out of the import (--project NAMES); when the archive holds the project stored here as {holder}, import it on a machine that has neither, or qargi project remove {holder} first and import again

### runtime-unusable

- Rule: An extra runtime is sealed, local, started by a command, and not the project's own.
- Why: qargi local run starts a member of an extra runtime itself, so it must be a definition qargi has reviewed that it can start.
- Exit 1, live.
- Fields: `verb` (verb), `name` (label), `why` (enum:not-sealed,not-local,not-command,is-primary).
- Message: `the runtime {name} cannot be enabled as an extra runtime of this project ({why})`
- Next, for a lead: qargi provider check {name} (a library pack is sealed with qargi provider seal), or choose a runtime that serves the local surface and is started by a command (qargi provider list); the project's own runtime is not an extra one

### runtime-reads-unacknowledged

- Rule: The owner's approval of a runtime that does not confine reads says so.
- Why: a member on such a runtime can read what the account can read, the owner's own sessions among it, and the owner approves that knowingly.
- Exit 1, live.
- Fields: `verb` (verb), `name` (label), `context` (enum:lead,host).
- Message: `the approval of the runtime {name} does not carry the phrase the plan printed: reads are not confined`
- Next, for a lead: ask the owner again, showing the plan, and apply with --plan TOKEN (the token is still good) and the owner's own words, which must contain the phrase; do not write the phrase for the owner
- Next, in the owner's own session (`host`): approve again with --plan TOKEN (the token is still good) and words that carry the phrase the plan printed

### runtime-option-unacknowledged

- Rule: The owner's approval of a run option says what it opens.
- Why: an option of a runtime changes what its members may do for a project (a tool that runs outside the sandbox and may spend, say), and the owner approves that knowingly, in words that carry the phrase the option's definition names.
- Exit 1, live.
- Fields: `name` (label), `option` (name), `context` (enum:lead,host).
- Message: `the approval of the option {option} of the runtime {name} does not carry the phrase the plan printed`
- Next, for a lead: ask the owner again, showing the plan, and apply with --plan TOKEN (the token is still good) and the owner's own words, which must contain the phrase the plan printed; do not write the phrase for the owner
- Next, in the owner's own session (`host`): approve again with --plan TOKEN (the token is still good) and words that carry the phrase the plan printed

### runtime-option-class

- Rule: A run option is for the run classes its definition names.
- Why: an option of a runtime opens a tool outside the member's sandbox, which the read-only barrier of a runtime does not hold, so a read-only run gets only an option whose declaration names read-only among its classes, whatever its profile says.
- Exit 1, live.
- Fields: `name` (label), `option` (name).
- Message: `the option {option} of the runtime {name} is for write runs, and this run is read-only`
- Next, for a lead: take the option out of the profile of this run (profiles.NAME.options), or prepare the task for a write role

### runtime-barrier-missing

- Rule: A read-only role needs the barrier of its own runtime; the acceptance of the project's own runtime does not count.
- Why: an acceptance was given for one runtime's missing barrier, and another runtime's missing barrier is another risk.
- Exit 1, live.
- Fields: `name` (label).
- Message: `the runtime {name} has no read-only barrier, so a read-only role is refused on it`
- Next, for a lead: run the read-only role on a runtime that has a barrier (qargi provider show {name} says what its barrier claims), or leave --runtime out

### runtime-not-enabled

- Rule: A run uses a runtime the project enabled.
- Why: an extra runtime changes what a member may run on (another barrier, another sign-in), so the owner approves each one for the project, and a request names none that is not approved.
- Exit 1, live.
- Fields: `name` (label).
- Message: `the runtime {name} is not enabled for this project, so a request cannot be resolved in it`
- Next, for a lead: choose the project's own runtime or one it enabled (qargi provider runtimes PROJECT lists them); enabling one is the owner's approval: qargi provider enable PROJECT --runtime {name}

### runtime-profile-model

- Rule: A profile's model belongs to the runtime the profile is resolved in.
- Why: a model id is the catalog of one runtime; resolved in another it would name a model that runtime does not offer, or run another model than the profile says.
- Exit 1, live.
- Fields: `name` (label), `profile` (label).
- Message: `the profile {profile} names a model that the runtime {name} does not offer`
- Next, for a lead: give the profile a tier in place of its model (a tier is resolved in the catalog of each runtime), or resolve it in a runtime that offers the model; qargi agent models lists each profile in its runtime

### runtime-hidden-path

- Rule: A member sees its clone, contract and OUT.
- Why: a run whose member would not see what it works with starts and fails in a way that looks like the member's fault: the sandbox of some runtimes hides a place (a /dev of its own hides /dev/shm) that a scratch directory or a run's temporary directory may be in.
- Exit 1, planned.
- Fields: `name` (label).
- Message: `the member of this run on {name} would not see what it works with: the runtime's sandbox hides the place the run is in`
- Next, for a lead: prepare the run again with --scratch on another filesystem, for example a directory under your home such as ~/.cache/qargi-runs; when only its TMP is hidden, prepare the run again: its TMP is then made on disk in the run

### member-skills-name-collision

- Rule: A run's managed member skills share no name with a skill its checkout commits.
- Why: a client such as codex loads the skills a checkout commits under .agents/skills on its own, beside the managed skills qargi delivers; with two skills of one name, which one the model followed cannot be told, so the approved source of what the member read would be ambiguous.
- Exit 1, live.
- Fields: `names` (name-list).
- Message: `the clone commits a skill under .agents/skills at the base with the name of a managed member skill selected for this run ({names}): the run was not made, prepare removed what it made, and nothing was registered`
- Next, for a lead: the skill that the repository commits under .agents/skills at the base takes another name (rename or remove it there, on a commit of the base branch), or the role's selection leaves that pack out (qargi skill effective PROJECT ROLE --runtime RUNTIME shows the selection; a link removed with qargi packs, or the role's packs_off), then run qargi local prepare again

### owner-answer-unapproved

- Rule: A change of an owner answer takes a plan token and the owner's words.
- Why: owner.principal, owner.application, owner.grant_application, owner.signing, release.tag_sign, grants.enabled and grants.epoch say who the owner is to qargi, which credential of the owner's keys counts, where the owner's key may sign (owner.signing), whether release tags are signed by the owner and whether grants are honoured: a change of any of them decides who may approve what.
- Exit 1, live.
- Fields: none.
- Message: `the change of an owner answer has no plan token and owner's words that cover it`
- Next, for a lead: show the plan to the owner, then apply with qargi project set PROJECT PATH VALUE --plan TOKEN --approved and the owner's own words; a whole answers file (project init, new, attach) must hold the owner answers as stored
- Printed at 2 sites; the catalogue lists them.

### repo-path-unapproved

- Rule: A change of the repository of a project whose rules ask more takes a plan token and the owner's words.
- Why: a session reads the owner's rules of the projects that hold its repository (qargi prefs): with another repo.path the sessions in the old repository no longer read the ones that ask more.
- Exit 1, live.
- Fields: none.
- Message: `the change of repo.path takes rules of the owner that ask more from a repository and has no plan token and owner's words that cover it`
- Next, for a lead: show the plan to the owner, then apply with qargi project set PROJECT repo.path DIR --plan TOKEN --approved and the owner's own words; a whole answers file (project init) keeps repo.path as stored
- Printed at 2 sites; the catalogue lists them.

### push-answer-unapproved

- Rule: A widening of a push answer takes a plan token and the owner's words.
- Why: lead.push.local, lead.push.cloud, lead.push.branch_pattern, lead.push.merge, lead.push.release, branches.push_features, branches.push_develop and branches.develop_deploys say what is pushed to origin without the owner being asked each time: a wider one is the owner's to give.
- Exit 1, live.
- Fields: none.
- Message: `the widening of a push answer has no plan token and owner's words that cover it`
- Next, for a lead: show the plan of the eight push answers to the owner, then apply with qargi project set|unset PROJECT PATH --plan TOKEN --approved and the owner's own words; a narrowing takes neither; a whole answers file (project init, new, attach) holds the push answers as stored or narrower
- Printed at 2 sites; the catalogue lists them.

### check-answer-unapproved

- Rule: Changing the checks of a project takes a plan token and the owner's words.
- Why: test_command, gates and release.test_command are what a pass of the whole suite means and task_check.sandbox what the task check can see, and every step that runs by itself rests on them; no rule can tell a weaker command from a stronger one, so every change is asked, but for a sandbox profile built into qargi that is no looser than the stored one; a second project on the same repository with other checks would go round them, so bringing one there is asked too.
- Exit 1, live.
- Fields: none.
- Message: `the change of the checks has no plan token and owner's words that cover it`
- Next, for a lead: show the plan of the four answers to the owner, then apply with qargi project set|unset PROJECT PATH --plan TOKEN --approved and the owner's own words; a whole answers file (project init --force) holds them as they are stored; the first set-up of a project stores them under its own approval, with the checks of the projects that hold the repository already
- Printed at 4 sites; the catalogue lists them.

### trailer-rule-unapproved

- Rule: Weakening the attribution rule takes a plan token and the owner's words.
- Why: review.trailer_policy reject stops a finish that would carry an attribution line, and a check has no override: switching it off, taking a key out of review.reject_trailers, or adding a branch whose commits are never read (repo.long_lived, upstream.into) lets such a commit through.
- Exit 1, live.
- Fields: none.
- Message: `the weakening of the attribution rule has no plan token and owner's words that cover it`
- Next, for a lead: show the plan of the four answers of the rule to the owner, then apply with qargi project set|unset PROJECT PATH --plan TOKEN --approved and the owner's own words; switching the rule on or making it stricter takes neither; a whole answers file (project init, new, attach) holds the rule as stored or stricter
- Printed at 2 sites; the catalogue lists them.

### repo-url-sign-in

- Rule: The stored address of a repository holds no sign-in.
- Why: the answers are printed, logged and handed on, and what stands before the @ of an address, or in its query, is often a token or a password.
- Exit 1, live.
- Fields: `verb` (verb), `from` (enum:origin,option,answers,value,stored,archive).
- Message: `{verb}: the address of the repository ({from}) holds a sign-in; it is not shown, and nothing was stored`
- Next, for a lead: run it again with the plain address, https://HOST/OWNER/REPO, as --url, in the answers file or as the value of repo.url. For one in the stored answers, first: qargi project set NAME repo.url https://HOST/OWNER/REPO. For one in an archive: that same command where the archive was made, then a new export, or an import that names the other projects with --project. A sign-in belongs in a credential helper of git

### project-no-url

- Rule: A verb that needs the repository's address on a host runs only on a project that has one.
- Why: a cloud agent clones the repository from its URL and a release is published at it; a project whose repo.url is empty is on this machine only.
- Exit 1, live.
- Fields: `verb` (verb), `project` (label).
- Message: `{verb} needs the URL of the repository, and {project} has none stored (repo.url is empty)`
- Next, for a lead: give it one, then run the verb again: qargi project set {project} repo.url URL (the https address of the repository on its host)

## Class release

### release-notes-empty

- Rule: A release has notes.
- Why: a release with no notes says nothing about what changed.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `the unreleased section of the changelog is empty, and no changelog fragment stands in for notes`
- Next, for a lead: write the notes, pass --allow-empty-notes, or set the answer release.changelog.fragments so that the fragments count as notes

### release-notes-too-long

- Rule: Notes the lead wrote for a release fit the page they are sent to.
- Why: GitHub.com refuses a release body over 125000 characters, and notes a lead wrote are sent as written: only the changelog section is shortened, by a rule that says so in the notes.
- Exit 1, live.
- Fields: `verb` (verb), `chars` (count), `limit` (count).
- Message: `the notes file has {chars} characters, more than the {limit} a release page holds; it is not shortened`
- Next, for a lead: shorten the notes file, or publish the changelog section instead (leave out --notes-file and the answer release.notes_file), then run {verb} again; nothing was changed

### release-fragments-unfolded

- Rule: A release branch holds no unfolded changelog fragment when it is pushed or finished.
- Why: a fragment left in the directory is a note that never reached the changelog.
- Exit 1, live.
- Fields: `verb` (verb), `count` (count).
- Message: `{count} changelog fragments are left unfolded, or the released section of the changelog is empty`
- Next, for a lead: fold them in the fix worktree, commit, then run qargi release fix VER --record

### release-pr-identity

- Rule: The release branch and pull request must match the expected repository, target, head and pull request number.
- Why: checks or approval for another pull request cannot authorize this release.
- Exit 1, live.
- Fields: `verb` (verb), `phase` (enum:before-push,after-push,plan,apply,resume,final).
- Message: `{verb} could not confirm the release pull request identity`
- Next, for a lead: check the branch on origin and the open pull requests into master, then inspect release status before retrying

### release-pr-checks

- Rule: Release finish requires passing checks for the confirmed pull request. Only checks that cannot be read, and checks that all passed on a head without a workflow, can be passed over, in the owner's words and with a recorded pass of the whole suite at the released head.
- Why: the release needs evidence that the tests passed on the exact head being released.
- Exit 1, live.
- Fields: `verb` (verb), `phase` (enum:plan,apply,resume,final), `checks` (label).
- Message: `release finish lacks passing pull request checks ({checks})`
- Next, for a lead: check release status, resolve the CI problem and plan the finish again. When checks are rejected and the released head has a workflow, it may lack the two lines that docs/flow/git-flow.md asks for

### push-recovery-destination

- Rule: Recovery must check the destination of the attempted release push.
- Why: another repository cannot establish whether the signed tag and branches reached that destination.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `cannot confirm the attempted push at its recorded destination: restore origin's push address before recovery`
- Next, for a lead: check the original push address and retry release finish there

### tag-foreign

- Rule: An owner-signed release uses only the tag object its finish signed and recorded, here and at the publication repository.
- Why: a tag of the release's name at another object (made by hand, by another run, or a lightweight one on the same commit), here or at the publication repository where publish creates the release, is not the one the owner signed: the steps after finish (assets, sign, site, publish) would build, sign or publish another tag, and deleting it could lose someone's work.
- Exit 1, live.
- Fields: `verb` (verb), `tag` (name).
- Message: `the tag {tag} is not the object the owner signed and the release recorded: it is neither used nor deleted`
- Next, for a lead: look at the tag (git show {tag}); when it is not wanted remove it yourself, then run {verb} again; nothing was changed

### push-dest-multiple

- Rule: The push of an owner-signed release goes to one receiving repository.
- Why: master, the second target and the tag go in one atomic push, and git makes a push all or none at one receiving repository only.
- Exit 1, live.
- Fields: `verb` (verb), `count` (count).
- Message: `origin pushes to {count} addresses, and the push of an owner-signed release goes to one`
- Next, for a lead: give origin one push address (git remote set-url --push origin ADDRESS), then run {verb} again; nothing was changed

### push-uncertain

- Rule: A push of an owner-signed release whose outcome is unknown is resolved by looking at the push address, never by guessing.
- Why: a lost answer or a death after the push leaves origin with the new refs, the old ones or a mix of them, and only the first two say what comes next.
- Exit 1, live.
- Fields: `verb` (verb), `tag` (name).
- Message: `the push address holds neither what the finish of {tag} pushes nor what was there before`
- Next, for a lead: look at origin; once it holds the three new ids or the three old ones, run {verb} again; every ref here and the record are kept

## Class research

### research-online-needed

- Rule: A verb reaches the network only when it is given --online.
- Why: a request to an outside host sends the typed terms and is written to the fetch log; without the flag a verb works from the local cache, so nothing leaves the host that was not asked for.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `{verb} would reach the network and was not given --online, and the local cache does not answer it`
- Next, for a lead: run {verb} again with --online (each request is logged and sends only the typed terms); discover search, show, install and research take --online --dry-run to print the requests first, tool import and packs outdated do not; nothing was fetched
- Printed at 1 site; the catalogue lists them.

### research-host-not-listed

- Rule: Research and discovery reach only the hosts their source lists, at every hop.
- Why: a redirect or a link to another host would send the request where nobody reviewed; the destination is checked before the request is made, so a host that is not listed receives none, and the refusal does not print that host, which is text the source chose.
- Exit 1, live.
- Fields: `verb` (verb), `source` (name).
- Message: `{verb}: a redirect or a link of the source {source} leads to a host it does not list; no request was made to that host`
- Next, for a lead: qargi discover sources lists each source with its hosts; the sections that needed the other host stay unknown, and a source gains a host only by an edit of its entry that the owner reviews
- Printed at 1 site; the catalogue lists them.

### research-address-refused

- Rule: A request goes only to a public address, the one that was checked.
- Why: a listed name that resolves to a loopback, private or link-local address would reach this host or its network instead of the source, so each hop is resolved, checked and pinned to the address that was checked.
- Exit 1, live.
- Fields: `verb` (verb), `host` (name), `range` (enum:loopback,private,link-local,multicast,reserved).
- Message: `{verb}: {host} resolves to a {range} address; no request was made to it`
- Next, for a lead: nothing was fetched from that host and its sections stay unknown; behind a proxy or a resolver that gives private addresses research fails closed: run it where the source is reached directly
- Printed at 1 site; the catalogue lists them.

### research-budget

- Rule: A research operation stays within its budget of requests, bytes and time.
- Why: a source that answers without end, or a long chain of pages, would hold the verb and fill the cache; the budget ends the run and marks the sections it did not reach unknown instead of guessing them.
- Exit 1, live.
- Fields: `verb` (verb), `limit` (enum:requests,bytes,body,seconds), `sections` (label-list).
- Message: `{verb} reached its limit of {limit}; the sections it did not reach are unknown: {sections}`
- Next, for a lead: the report keeps what was fetched; read it as it is, or run {verb} again later with --refresh for the unknown sections
- Printed at 1 site; the catalogue lists them.

### research-entry-mismatch

- Rule: A research report, or the registry entry a draft was written for, describes the entry being imported.
- Why: the report is bound into the plan the owner approves, and a report of another entry, version or repository would put another candidate's signals in front of the owner; a registry draft is held to the server its entry names, or an edited endpoint would be approved as that entry.
- Exit 1, live.
- Fields: `verb` (verb), `report` (sha), `name` (name), `moved` (label-list).
- Message: `{verb}: the research report or registry entry {report} describes another entry than {name} (differs: {moved}); no plan was made`
- Next, for a lead: select a report of this entry with --research DIGEST (qargi discover research ID --online makes one), or go on with --research none; for a registry draft whose server is not the one its entry names (differs: remote-url) write the draft again with qargi discover install ID
- Printed at 1 site; the catalogue lists them.

### research-source-unreachable

- Rule: A source that does not answer leaves its sections unknown, never filled in.
- Why: a page that failed says nothing about the candidate; a default in its place would read as a fact, so the sections it would have given are unknown and the report says which source failed.
- Exit 1, live.
- Fields: `verb` (verb), `source` (name), `sections` (label-list).
- Message: `{verb}: the source {source} could not be reached; these sections are unknown: {sections}`
- Next, for a lead: run {verb} again later with --online --refresh; the report keeps what the other sources gave
- Printed at 1 site; the catalogue lists them.

## Class runtime-lookup

### runtime-program-unresolved

- Rule: A local run starts a native program: one named by the command on PATH, the target of a plain launcher, or the program the owner pinned.
- Why: a script or a wrapper in front of a runtime can start anything, and what it starts is neither hashed nor the one file bound into the member sandbox; a plain launcher that only executes one absolute program is read and never run, and its target is what runs.
- Exit 3, live.
- Fields: `verb` (verb), `exe` (name), `runtime` (label), `passed` (path-list).
- Message: `{verb}: no native program for '{exe}' of runtime {runtime}; passed over: {passed}. A run starts a native program, the target of a plain launcher (exec /ABS ... "$@") or the program the owner named`
- Next, for a lead: the notes after this say why each entry was passed over; put the native program, or a plain launcher of it, named {exe} first on PATH, or ask the owner to pin the program for the project with qargi provider accept {runtime} --surface local --executable PATH (with --script PATH for a script run by a native interpreter)

## Class seat-door

### seated-project

- Rule: A marshal claim, take or release is not run on a seated project (R27).
- Why: the seat decides who leads.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the project is seated, so claim, take and release are refused`
- Next, for a lead: use the seat's own transfer verbs

### assignment-invalid

- Rule: An assignment is well formed and names nothing reserved or unsafe (R4, R5, R18, R19, R28, R89).
- Why: an assignment decides who leads.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the assignment breaks the rules of its shape, names a reserved value or declares an unsafe path`
- Next, for a lead: correct the assignment and submit it again

### transfer-open

- Rule: A new assignment waits while a transfer is open (R43).
- Why: two transfers at once cannot both be fenced.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: a transfer is open, so a new assignment is refused`
- Next, for a lead: finish or abort the open transfer first

### abort-after-fence

- Rule: A transfer cannot be aborted once the old lead is fenced (R42).
- Why: the old lead is gone.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the transfer is past the fence and cannot be aborted`
- Next, for a lead: complete the transfer

### fence-required

- Rule: A transfer goes past the fence only with an accepted fence (R36).
- Why: the old lead must be proven ended first.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the step needs an accepted fence and there is none`
- Next, for a lead: record the fence, then take the step

### fence-unproven

- Rule: A fence proves the end of this epoch (R20, R29).
- Why: a fence that proves nothing lets two leads write.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the fence does not prove the end of this epoch`
- Next, for a lead: give a fence the transition allows, with proof

### readback-mismatch

- Rule: The read-back matches what the project says (R49).
- Why: the incoming lead must believe what is true.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the read-back does not match`
- Next, for a lead: read again from the stored records and submit the new read-back

### readback-exhausted

- Rule: A transfer allows three failed read-backs (R39).
- Why: a lead that cannot read the project should not take it.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: a third read-back failed`
- Next, for a lead: the owner decides: abort the transfer or assign again

### note-digest-mismatch

- Rule: The handoff note is the one recorded (R41, R47).
- Why: a changed note is another note.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the digest of the note differs from the recorded one`
- Next, for a lead: send the note that was recorded, or record the new one

### note-invalid

- Rule: The handoff note verifies and belongs to this transfer (R47).
- Why: a note of another transfer or version proves nothing.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the note does not verify, or names another transfer or version`
- Next, for a lead: write the note again for this transfer

### seat-changed

- Rule: A seat write sees the seat it read (R12).
- Why: two writers must not overwrite each other.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the seat changed while this write was made`
- Next, for a lead: read the seat again and repeat the write

### refs-backend-active

- Rule: The shared refs backend and a seat exclude each other (R74).
- Why: the two keep the marshal's records in different places.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the shared refs backend is on`
- Next, for a lead: run marshal disable first, or leave the project unseated

### approval-refused

- Rule: A verb given --approved on a seated project is refused unless qargi host runs it (R76).
- Why: an approval is the owner's, typed outside the lead's session.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: --approved is given on a seated project outside qargi host`
- Next, for a lead: show the plan to the owner; the owner runs the apply as qargi host VERB

### authority-store-unsafe

- Rule: The authority store and the roots are safe paths (R8, R88, R89).
- Why: a store a lead can edit is no authority.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the authority store or a root is unsafe or unset`
- Next, for a lead: tell the owner: it is the owner's to repair

### content-too-large

- Rule: A record is within its limit (R18).
- Why: a record is read whole.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the record is larger than its limit`
- Next, for a lead: write a shorter record

### content-invalid

- Rule: A record other than an assignment keeps to its shape (R18, R22, R32).
- Why: a record that does not parse proves nothing.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the record breaks the shape of its kind`
- Next, for a lead: correct the record and submit it again

### symlink-refused

- Rule: No path of the seat's stores is a symbolic link (R88).
- Why: a link can point a write elsewhere.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: a path of the seat's stores is a symbolic link`
- Next, for a lead: replace the link with the directory it stands for

### caretaker-not-vacant

- Rule: A caretaker order waits for a vacant seat (R75).
- Why: a lead holds the seat.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: a lead holds the seat, so a caretaker order is refused`
- Next, for a lead: wait for the seat to be vacant

### host-in-sandbox

- Rule: qargi host runs only outside every sandbox, with a passed proof (R33, R103).
- Why: the owner's own session is what the approvals rest on.
- Exit 1, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: qargi host was refused: the proof outside the sandbox failed`
- Next, for a lead: run it in the owner's own session, not in the lead's

### member-sandbox-off

- Rule: Local dispatch requires a member sandbox unless the owner accepts unboxed writes for this project and runtime.
- Why: a member without one could reach what the lead holds.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `{verb} cannot sandbox this member. Reviews always require a sandbox`
- Next, for a lead: check member-sandbox in qargi doctor PROJECT. Only the owner can accept unboxed writes with qargi provider accept NAME --surface local --no-sandbox

### push-refused

- Rule: A push that a managed lead asked for is made only when the relay's checks pass, and a refused one moves nothing local (R107).
- Why: the relay pushes for the lead outside every sandbox, so its checks decide what the remote takes; a verb that went on after a refusal would move local branches for a push that never happened.
- Exit 1, planned.
- Fields: `verb` (verb), `relay_code` (enum:intake-refused,policy-ref-closed,policy-delete-closed,develop-needs-owner-finish,lease-stale,objects-unavailable,objects-too-large,objects-fsck,objects-not-commit,policy-not-fast-forward,policy-develop-shape,secret-scan-found,secret-scan-unavailable,gate-no-pass,grant-refused,seat-moved,remote-rejected), `intake_code` (enum:null,content-too-large,content-invalid), `checks` (label-list).
- Message: `the relay refused the push request from {verb} ({relay_code}, intake {intake_code}, failed checks {checks}). Nothing local moved`
- Next, for a lead: read the relay's code and the failed checks in R106 of the lead seat contract. Do not push another way

## Class seat-gate

### seat-record-invalid

- Rule: The answers file of a seated project is readable and its marker valid (R54).
- Why: the seat cannot be judged from records that cannot be read.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the answers of the project cannot be read, or hold an invalid marker`
- Next, for a lead: stop and tell the owner: a lead cannot repair the seat records

### seat-record-missing

- Rule: A seated project has its assignment file and its projection (R55).
- Why: a session the supervising layer did not assign has no seat.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: this session has no bound seat record for a seated project`
- Next, for a lead: stop and tell the owner: this session was not assigned the seat

### records-disagree

- Rule: The assignment file and the projection agree on the holder (R56).
- Why: a competing session with another unit's file is not the holder.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the assignment of this session and the projection of the seat disagree`
- Next, for a lead: stop: this session is not the holder; tell the owner

### previous-epoch

- Rule: The assignment file is not of an earlier epoch than the projection (R57).
- Why: a stale lead is refused after the cutover.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: this session holds the seat of an earlier epoch`
- Next, for a lead: stop: the seat moved on; tell the owner

### projection-stale

- Rule: The projection is as new as the assignment file (R58).
- Why: a write must not run on a projection that has not caught up.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the projection of the seat is older than the assignment`
- Next, for a lead: wait until the projection is current, then run the verb again; read-only verbs still run

### transfer-in-progress

- Rule: No lead verb changes the project while a transfer is open (R60).
- Why: the handoff must see a project that does not move.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: a lead transfer is open, so a lead verb that writes is refused`
- Next, for a lead: finish the transfer with its own verbs, or wait for it to end

### readback-pending

- Rule: No lead verb changes the project while a read-back is pending (R61).
- Why: the incoming lead has not confirmed what it believes.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: a read-back of the incoming lead is pending, so a lead verb that writes is refused`
- Next, for a lead: submit or wait for the read-back, then run the verb again

### seat-vacant

- Rule: A vacant seat is held by nobody who may write (R62).
- Why: a project with no lead is looked after only by a caretaker.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the seat of the project is vacant`
- Next, for a lead: ask the owner to assign a lead or a caretaker

### not-assigned

- Rule: A verb of class owner is not run by an assigned lead (R59).
- Why: the owner's verbs are the owner's, run outside the lead's session.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: this verb is the owner's and this session is not the owner`
- Next, for a lead: ask the owner to run it as qargi host VERB, in the owner's own session

### caretaker-denied

- Rule: A caretaker runs no lead verb that writes (R63).
- Why: a caretaker keeps the project looked after; it does not lead.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: a caretaker may not run this verb`
- Next, for a lead: run only qargi env check, doctor, packs check or marshal caretaker request, or ask the owner for a lead

### gate-error

- Rule: A gate that cannot answer refuses (R67).
- Why: no answer is not permission.
- Exit 77, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the gate of the seat could not answer, so the verb was refused`
- Next, for a lead: tell the owner: run the verb again, and if it is refused again the gate itself needs a look

## Class seat-push

### push-remote-unreachable

- Rule: A push request whose remote the relay could not ask changed nothing and may be tried again (R107).
- Why: the relay could not reach the remote, so nothing was pushed; the same command run again writes the same request.
- Exit 3, planned.
- Fields: `verb` (verb).
- Message: `{verb} is refused: the relay could not ask the remote, so nothing was pushed and nothing local moved`
- Next, for a lead: run the same command again once the remote is reachable; it writes the same request and reads its result

## Class state

### runtime-drift

- Rule: A run starts on the runtime it was prepared for.
- Why: a run was prepared against one runtime's definition, catalog, barrier and policy, and the owner approved that runtime for the project; started on another, or on the same one changed since, it would run on what nobody looked at.
- Exit 1, live.
- Fields: `verb` (verb), `name` (label), `why` (enum:not-enabled,not-usable,changed).
- Message: `the run was prepared for the runtime {name}, which it can no longer start on ({why})`
- Next, for a lead: prepare the run again (qargi local prepare, with --runtime {name} if it is still the one to use); not-enabled: the project no longer lists the runtime (qargi provider runtimes PROJECT), not-usable: it is no longer sealed, local or started by a command (qargi provider check {name}), changed: its definition, catalog, profile or policy is not what it was at prepare

### runtime-signin-expiring

- Rule: A member run starts only when its private copy of the sign-in outlasts the run.
- Why: a private copy of a sign-in cannot be refreshed by the runtime (it holds a placeholder in place of the refresh token, so that runs sharing one sign-in do not race on it), only the real sign-in is, by the refresh the runtime declares or by a login; a run that outlived the token in the copy would fail half way, after its member had spent its time.
- Exit 1, live.
- Fields: `name` (label), `path` (path), `left` (count), `bound` (count), `bound_from` (enum:timeout-option,definition,default), `margin` (count), `cause` (enum:margin,bound-exceeds,refresh-failed), `login` (name).
- Message: `the sign-in {path} for {name} member runs ends in {left} s, less than the run's bound of {bound} s (set by {bound_from}) plus a margin of {margin} s ({cause}): no member is started`
- Next, for a lead: sign in again for members with {login}, which makes a new sign-in, then start the run again (qargi local run); cause bound-exceeds: the bound alone is longer than the time left, and a new sign-in lasts only as long as the runtime gives one, so lower --timeout; the bound is --timeout, else the definition's timeout_s; cause refresh-failed: the runtime declares a refresh of the real sign-in, which qargi ran once (or could not run) and which did not make the token last, so sign in again as said

### runtime-program-drift

- Rule: A runtime whose program the owner pinned starts only that file, as it was approved, and never falls back to PATH.
- Why: the pin (models.runtime_exec.local.RUNTIME) names the one program, and the one script, the owner approved by their sha256; a changed file is not the approved one, and a run that fell back to PATH would start a file nobody approved.
- Exit 1, live.
- Fields: `verb` (verb), `path` (path), `runtime` (label), `have` (name), `want` (name), `by` (name), `at` (name).
- Message: `{path} is not the file approved for {runtime} (sha256 {have}; approved {want} by {by} at {at})`
- Next, for a lead: the note after this says why; find out why the file changed (an update, a replaced file); when it is the file to use, the owner approves it again with qargi provider accept {runtime} --surface local --executable PATH (and --script PATH when a script is pinned), or removes the pin with --clear

### lane-busy

- Rule: A member run that asked for a bounded wait starts only when the lane of its sign-in is free by then.
- Why: the runs that share a plain sign-in link run one at a time, one holding the lock beside the sign-in for as long as its member runs (an hour for codex); a run started with --wait SECONDS has said how long it will queue (for that lock, and for the lock the refresh of a private sign-in takes before the run is recorded), and when the lane is still held at the bound it refuses before anything is recorded or made, so the lead can start it later or elsewhere without --again.
- Exit 1, live.
- Fields: `name` (label), `lock` (path), `wait` (count), `holder` (name), `age` (count).
- Message: `the lane {lock} of {name} member runs is held by {holder} (for {age} s) and the wait of {wait} s ended: no member is started and no attempt is recorded`
- Next, for a lead: start the run again when the lane is free: qargi local list --lanes shows the holder and the waiters; a longer --wait queues for longer, none queues without a bound (the default); the refusal used up no attempt, so no --again

### clean-plain-resume-discard

- Rule: A cleanup that began as a plain clean is finished as a plain clean.
- Why: a plain clean keeps every side file of the run or stops with nothing removed; finished as a discard, a file it would have refused (one over 64 MiB, say) would be dropped although nobody decided to drop the run.
- Exit 1, live.
- Fields: `run` (path).
- Message: `the cleanup of {run} began as a plain clean and is finished as one, so --discard is refused; nothing was removed`
- Next, for a lead: run qargi local clean {run} without --discard; a file it refuses (one over 64 MiB, say) is moved out of the directory it names first

### widen-lead-only

- Rule: Only the lead widens the SCOPE of a run.
- Why: a widened SCOPE lets review check and review apply take in paths the lead did not hand out; a member that could widen its own SCOPE would set its own limit.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `qargi review widen is the lead's, and this call is a member's (the member mark is set, or it is made from a directory in a run: its clone, OUT or TMP); nothing was changed`
- Next, for a lead: run it as the lead from a directory outside the run; a member reports the path it needs (BLOCKED, naming the path) and the lead decides

### widen-refused

- Rule: A widened SCOPE adds plain paths, with a reason, to a run that is not taken in yet.
- Why: the record is the lead's account of why a path outside the SCOPE handed to the member was accepted: it only adds, it names each path written out, it never reaches the installed skills or agent definitions the guard protects, and a run already applied, closed or cleaned has nothing left to accept.
- Exit 1, live.
- Fields: `verb` (verb), `run` (path), `reason` (enum:read-only,taken-in,no-scope,path,nothing-to-add,no-reason).
- Message: `qargi review widen refuses {run} ({reason}); nothing was changed`
- Next, for a lead: the line above says what was refused; give each path written out (a file or a directory, relative, no pattern), a one-line reason with --why, and a run of yours that review apply has not taken in

### clean-report-patches

- Rule: A read-only run returns a report.
- Why: patches may contain work the report cannot preserve.
- Exit 1, live.
- Fields: `run` (path).
- Message: `{run} is a read-only run and its output holds patches. A read-only run's product is a report, never patches. Nothing was removed`
- Next, for a lead: preserve the patches outside the run and inspect the report before cleaning

### clean-review-open

- Rule: An open review of a feature is ended by feature review.
- Why: its verdict is nowhere else yet: a revise that went with its run would leave the head open to a kinder review.
- Exit 1, live.
- Fields: `run` (path), `name` (name).
- Message: `{run} is an open review of feature/{name} that is not taken in yet. The run is kept`
- Next, for a lead: qargi feature review NAME takes the report in and closes the run (--again drops it and keeps what it says); qargi local clean RUN --discard keeps the report and removes the run

### clean-report-missing

- Rule: A read-only run needs a usable report.
- Why: cleaning could lose the only remaining evidence of the review.
- Exit 1, live.
- Fields: `out` (path).
- Message: `{out} holds no manifest and no usable report.md or NAME-report.md. The run is kept`
- Next, for a lead: recover the member's report before cleaning

### clean-report-invalid

- Rule: The report and its paired manifest must be unambiguous.
- Why: cleanup cannot establish which findings to keep.
- Exit 1, live.
- Fields: `out` (path).
- Message: `missing, invalid or ambiguous report or paired manifest in {out}, so the run is kept`
- Next, for a lead: preserve the output and inspect the report and its manifest

### clean-manifest-missing

- Rule: A write run needs a manifest before ordinary cleanup.
- Why: a report alone cannot account for the returned patches.
- Exit 1, live.
- Fields: `out` (path).
- Message: `{out} holds no manifest`
- Next, for a lead: collect the work first, or use --discard to drop a run that produced none

### clean-archive-stale

- Rule: What changed after its archive was made is not removed.
- Why: what was written while or after the archive was made is not in it, and the removal would drop it.
- Exit 1, live.
- Fields: `run` (path).
- Message: `{run} changed while it was archived, so nothing was removed: something still writes to it`
- Next, for a lead: find and end what still writes to the run, then run the same command again: it makes another archive

### clean-archive-failed

- Rule: A discarded run is archived before it is removed.
- Why: a discard drops work that was never merged, and the archive is the only copy of it.
- Exit 1, live.
- Fields: `run` (path), `token` (token).
- Message: `no archive of {run} could be made, so nothing was removed (the lines above say why)`
- Next, for a lead: make room in the state directory, or move what is large out of the run, and run the discard again; else show the plan to the owner, and with the owner's words run qargi local clean {run} --discard --plan {token} --approved WORDS

### clean-output-link

- Rule: Cleanup requires the run's own output directory.
- Why: a link could point to unrelated evidence.
- Exit 1, live.
- Fields: `out` (path).
- Message: `linked output directory at {out}. The run is kept`
- Next, for a lead: preserve the run and inspect the link without following it

### clean-saved-report

- Rule: A saved report survives loss of its run directory.
- Why: the saved copy may be the only copy of the findings.
- Exit 1, live.
- Fields: `run` (path), `saved` (path).
- Message: `{run} is gone (directory gone), saved report in {saved}`
- Next, for a lead: verify the saved copy and preserve the report before discarding the run

### clean-merge-repo

- Rule: The merge check needs a local repository.
- Why: only a local branch can establish that the applied work has landed.
- Exit 1, live.
- Fields: `run` (path).
- Message: `cannot check the apply merge without a local repository for {run}`
- Next, for a lead: preserve the run and check the original repository

### clean-apply-unmerged

- Rule: Cleanup requires a confirmed merge of the privately recorded apply.
- Why: a reused branch can name a different commit.
- Exit 1, live.
- Fields: `run` (path), `tip` (sha).
- Message: `cleanup of {run} requires a confirmed merge of {tip}`
- Next, for a lead: preserve the run and inspect the applied commit before cleaning

### clean-commits-uncovered

- Rule: The collected history must cover every local branch and HEAD.
- Why: uncollected commits may be the only copy of the work.
- Exit 1, live.
- Fields: `clone` (path), `count` (count).
- Message: `{clone} holds {count} commit(s) on HEAD or other local branches outside the collected history. They were never applied or coverage cannot be proved. The run is kept`
- Next, for a lead: preserve that work before cleaning

### clean-commits-unknown

- Rule: Ordinary cleanup requires inspectable clone history.
- Why: unreadable history can hide uncollected commits.
- Exit 1, live.
- Fields: `clone` (path).
- Message: `cannot inspect commits in {clone}, state is unknown, so the run is kept`
- Next, for a lead: preserve the clone and resolve the inspection failure

### clean-refs-unknown

- Rule: Cleanup needs a completed observation under known ref authority.
- Why: a failed observation cannot establish which refs moved.
- Exit 1, live.
- Fields: `run` (path).
- Message: `cannot establish ref authority or complete observation for {run}. The run is kept`
- Next, for a lead: preserve the evidence and resolve the observation failure before retrying

### clean-diagnostics-unpublished

- Rule: Ordinary cleanup requires publication of the ref diagnostics.
- Why: the evidence of a successful comparison would be lost.
- Exit 1, live.
- Fields: `run` (path).
- Message: `ref diagnostics for {run} were not published. The run is kept.`
- Next, for a lead: inspect the diagnostic paths and retry clean

### archive-apply-missing

- Rule: Archive removal requires a completed private apply.
- Why: an archive of output does not cover work in the clone.
- Exit 1, live.
- Fields: `run` (path).
- Message: `archive removal requires a completed private apply for {run}`
- Next, for a lead: preserve the run and inspect the private apply record

### archive-authority-changed

- Rule: Only the archived legacy write run may be removed.
- Why: a different run or changed authority invalidates the archive decision.
- Exit 1, live.
- Fields: `run` (path).
- Message: `archive authority changed for {run}`
- Next, for a lead: preserve the run and compare the archive and registration

### archive-run-gone

- Rule: The archived run must remain present until removal.
- Why: removing its record after scratch loss could destroy the remaining copy.
- Exit 1, live.
- Fields: `run` (path).
- Message: `archived run disappeared ({run})`
- Next, for a lead: preserve its saved evidence and inspect the archive

### archive-refs-incomplete

- Rule: Archive removal needs a complete ref comparison.
- Why: an interruption is not evidence of ref drift.
- Exit 1, live.
- Fields: `status` (count).
- Message: `ref observation did not complete (exit {status})`
- Next, for a lead: preserve the archive and retry the comparison

### verify-output-link

- Rule: Verification requires the run's own output directory.
- Why: a link could substitute another product.
- Exit 1, live.
- Fields: `out` (path).
- Message: `linked output directory, cannot verify {out}`
- Next, for a lead: inspect the link and recover the original output

### verify-generation-unsaved

- Rule: Passing verification requires a saved generation.
- Why: the ref observation must remain bound to the verified output.
- Exit 1, live.
- Fields: `run` (path).
- Message: `saving verification failed for {run}. Re-verification required`
- Next, for a lead: preserve the evidence and verify again once the generation can be saved

### verify-saved-report

- Rule: A recovered report must match the private record.
- Why: an unrelated report cannot stand in for the verified review.
- Exit 1, live.
- Fields: `run` (path).
- Message: `cannot recover the saved report of {run}`
- Next, for a lead: preserve the copy and inspect the report and registry evidence

### verify-legacy-unsaved

- Rule: A legacy verification must save a consistent copy before recording success.
- Why: replacing a conflicting collection or marking an incomplete copy verified would lose evidence.
- Exit 1, live.
- Fields: `run` (path).
- Message: `this verify marked nothing verified for {run}`
- Next, for a lead: preserve the existing evidence and resolve the refusal above

### close-verify-missing

- Rule: Manual close needs a passing verify of the current generation.
- Why: a previous verification cannot cover replacement patches.
- Exit 1, live.
- Fields: `run` (path).
- Message: `{run} has no passing verify of the current saved generation`
- Next, for a lead: run qargi local verify on the run first

### close-output-changed

- Rule: Manual close requires the verified output to match.
- Why: the manual application may have omitted later changes.
- Exit 1, live.
- Fields: `run` (path).
- Message: `output of {run} differs from its saved generation`
- Next, for a lead: preserve the changed output before manual close

### close-legacy-evidence

- Rule: Legacy manual close needs matching private evidence and no apply.
- Why: a manual close could mask missing patches or a pending merge.
- Exit 1, live.
- Fields: `run` (path).
- Message: `{run} needs a matching private verified copy and no apply evidence before manual close`
- Next, for a lead: preserve the run and inspect its saved series and any apply record

### close-diagnostics-unpublished

- Rule: Manual close requires publication of the ref diagnostics.
- Why: the comparison must remain available after close.
- Exit 1, live.
- Fields: `run` (path).
- Message: `ref diagnostics for {run} were not published. The run stays open.`
- Next, for a lead: inspect the diagnostic paths and retry close

### apply-checkout-remains

- Rule: An interrupted apply checkout must be accounted for.
- Why: it can contain independent work even after the branch disappears.
- Exit 1, live.
- Fields: `path` (path).
- Message: `interrupted checkout remains at {path}`
- Next, for a lead: preserve the run and inspect the checkout

### apply-children-unknown

- Rule: Recovery requires evidence that Git children have stopped.
- Why: an orphaned process may still be writing the branch or checkout.
- Exit 1, live.
- Fields: `run` (path).
- Message: `unfinished apply of {run}, Git-child liveness is unknown`
- Next, for a lead: preserve its evidence and check for active Git children before manual recovery

### apply-invalid-branch

- Rule: An interrupted apply must name a valid branch.
- Why: an invalid ref cannot identify the branch to recover.
- Exit 1, live.
- Fields: `record` (path).
- Message: `invalid interrupted branch in {record}`
- Next, for a lead: preserve the record and inspect the interrupted apply

### apply-evidence-conflict

- Rule: Recovery must match the private apply and saved collection.
- Why: a conflicting series or run identity could cause recovery of unrelated work.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `conflicting apply evidence for {branch} in {record}`
- Next, for a lead: preserve {branch} and {record}. Resolve the conflicting apply evidence before recovery

### apply-built-moved

- Rule: A built branch must still name the recorded tip.
- Why: finishing the apply would record the wrong work.
- Exit 1, live.
- Fields: `run` (path), `branch` (ref), `tip` (sha), `record` (path).
- Message: `an earlier apply of {run} built {branch} at {tip} and was cut off before it finished, but the branch moved or disappeared`
- Next, for a lead: preserve the branch and {record}. Inspect the change before manual recovery

### apply-retry-branch

- Rule: A retry must name the interrupted branch.
- Why: another branch cannot resume the recorded apply.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `different retry branch`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-worktrees-unknown

- Rule: The worktree listing must establish checkout ownership.
- Why: an incomplete or ambiguous listing cannot exclude another checkout.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `cannot inspect worktree list`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-base-changed

- Rule: The interrupted branch must still point at its base.
- Why: an advanced branch may contain new commits.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `interrupted branch advanced or cannot be read`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-checkout-missing

- Rule: A retry that unwinds a branch requires its own checkout.
- Why: the branch alone cannot prove ownership.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `missing interrupted checkout`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-checkout-unverified

- Rule: The interrupted checkout must still hold the recorded branch at its base with a readable index.
- Why: a replaced checkout could contain unrelated work.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `cannot inspect interrupted checkout`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-index-flags

- Rule: The interrupted index must expose tracked changes.
- Why: a clean status can omit files marked skip-worktree or assume-unchanged.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `index flags can hide tracked edits`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-checkout-dirty

- Rule: Only a proven clean interrupted checkout may be removed.
- Why: ignored and untracked files may be independent work.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `cannot prove a clean interrupted checkout at the recorded base`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-branch-raced

- Rule: The branch must still match its base at deletion.
- Why: a concurrent update could be lost.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `branch changed during recovery`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-branch-absence

- Rule: A missing branch must have no remaining checkout registration.
- Why: a leftover registration or failed ref lookup leaves ownership uncertain.
- Exit 1, live.
- Fields: `branch` (ref), `record` (path).
- Message: `cannot establish that the interrupted branch is absent`
- Next, for a lead: preserve {branch}, its worktree and {record}. Check for active Git children and inspect the branch before manual recovery

### apply-lead-only

- Rule: Only the lead applies the patches of a run.
- Why: review apply has local verify record the refs and the output the run is held to from then on; a member that could start it would set the record its own work is compared with.
- Exit 1, live.
- Fields: `verb` (verb).
- Message: `qargi review apply is the lead's, and this call carries the member mark (QARGI_MEMBER_RUN); nothing was applied`
- Next, for a lead: run it from a shell of your own, without QARGI_MEMBER_RUN; a member reports its output and the lead applies it

### apply-not-done

- Rule: review apply applies only a series whose verified manifest says status DONE.
- Why: review check passes a BLOCKED manifest, because it is the honest record of a failed task, but no review or judge overrides a failed check: patches of a run that did not finish its task, or whose report claims no known status, would put unfinished or failed work on a task branch.
- Exit 1, live.
- Fields: `verb` (verb), `out` (path), `status` (enum:blocked,other,none), `stage` (enum:before-verify,after-verify).
- Message: `{verb}: the manifest of {out} says status {status}, not DONE: only a series whose verified manifest says DONE is applied; nothing was applied ({stage})`
- Next, for a lead: a BLOCKED run is the record of a failed task: read its report and manifest, then give the work to a new run (qargi local prepare) and drop this one with qargi local clean RUN --discard; a status other than DONE or BLOCKED (other, none) is a member's malformed report, and the task is run again. Never edit the manifest to say DONE: a member's own red check stops the take-in. Refused before-verify, this apply did not verify the run; after-verify, the run stays verified as local verify left it, with the saved copy of what it saw

### prepare-tmp-replaced

- Rule: A run is recorded with the TMP that prepare made for it.
- Why: prepare makes TMP before it clones the repository and records it after; a directory that took its place in between would be given to the member as its writable TMP, with an identity and a generation token of its own that every later check accepts.
- Exit 1, live.
- Fields: `path` (path).
- Message: `the directory at the run's TMP {path} is not the one prepare made for it before it cloned the repository: the run is not recorded, prepare removed what it made, and the directory there is left as it is`
- Next, for a lead: find what put a directory at {path} (it is the lead's own: another process of yours under /dev/shm, QARGI_RUN_TMP or the scratch directory), then run qargi local prepare again

### prepare-no-done

- Rule: a run of a role that writes has a DONE from the start.
- Why: qargi runs the DONE on the task branch before the task can be merged, and takes it from what prepare recorded; a run without one could never be merged.
- Exit 1, live.
- Fields: `role` (label).
- Message: `role {role} writes, and --done names no check; no run was made`
- Next, for a lead: give the command that says the task is done with --done COMMAND (make test, bash tests/x.sh), with or without --task-file; it runs in a sandbox without network, on a bare checkout of the commit

### task-block-changed

- Rule: the task block of a run stays as prepare wrote it.
- Why: the block says which check and which paths the lead set; a block that says something else would have the returned work compared with a member's own terms.
- Exit 1, live.
- Fields: `run` (path), `part` (enum:missing,done,scope).
- Message: `the task block task.md of {run} is not the one that prepare wrote ({part}); nothing was taken in`
- Next, for a lead: do not trust the results of the run: look at what changed the file (the member, or an edit by hand), then prepare the task again; the DONE and the SCOPE of the run stand in the lead's registry

## Class suite-queue

### suite-queue-busy

- Rule: A whole-suite run that was given a bound on its wait for the suite queue is refused when the bound runs out.
- Why: two whole-suite runs of one user never overlap on a host, so a run waits for the slot of the one before it; a bound (--queue-wait SECONDS) lets a script or a supervisor stop waiting instead of holding its own verb for hours, and the refusal names the run that holds the slot so the wait is explained.
- Exit 1, live.
- Fields: `verb` (verb), `holder` (name), `waited` (count).
- Message: `the suite queue is busy: {holder} holds the slot, and the wait of {waited} s reached --queue-wait`
- Next, for a lead: qargi suite status shows the holder and the waiters; run {verb} again when the holder has ended, or without --queue-wait to wait for the slot; nothing was run, recorded or counted as an attempt

### suite-check-refused

- Rule: qargi suite run --at runs a command only on a commit of the repository of a stored project, in the environment the official run gets.
- Why: a check is evidence about one exact commit, run as feature verify runs its suite: a check of no commit, of a repository qargi has no answers for, or under a verify.environment the launcher cannot apply would be evidence about nothing; a check takes no waiver, because a waiver is the owner's, for one official run.
- Exit 1, live.
- Fields: `cause` (enum:no-project,rev-unknown,environment,launcher).
- Message: `suite run --at was refused ({cause}); the command did not run to a result and no line was written to the history`
- Next, for a lead: the line after this one says what is wrong: run the check in the repository of a stored project or set QARGI_PROJECT, name a commit of that repository, or correct verify.environment (docs/reference/verify-environment.md), which refuses feature verify at that head the same way

### suite-host-busy

- Rule: With the quiet start of this host set (qargi suite quiet), a whole-suite run that has the slot starts only on a host whose load per CPU fell to the bound within the wait, and whose scratch filesystem has the free space named.
- Why: a whole run on a host that other work keeps busy, or whose scratch filesystem is nearly full, fails for the host and not for the change, and costs the hours of a run that proves nothing; the bound is the host's and decides only when a run may start, never what a pass is.
- Exit 1, live.
- Fields: `verb` (verb), `cause` (enum:load,free-space), `waited` (count).
- Message: `{verb} did not start its suite: this host is busy ({cause}) by the quiet start of qargi suite quiet, and the slot was given back`
- Next, for a lead: the more line says what was found and the bound; run {verb} again once the work beside it has ended or the scratch filesystem has room, or change the setting of this host (qargi suite quiet shows it, qargi suite quiet --off removes it); nothing was run, recorded or counted as an attempt, and no waiver was spent

## Class suite-serve

### suite-serve-refused

- Rule: A host makes a whole-suite run for another host only for a request it can check whole: the same project, command, environment and qargi, the exact commit with its tree and refs, and a key that signs.
- Why: the result of the run is signed here and counts on the asking host for exactly what was asked; a run of another commit, under another command or by other code, or one whose result cannot be signed, would cost an hour or more and count for nothing, or for something nobody asked.
- Exit 1, live.
- Fields: `cause` (enum:request-invalid,project,identity-differs,qargi-differs,bundle-incomplete,bundle-digest,bundle-invalid,key,clone,object-missing,tree-differs,refs,start,failed).
- Message: `the request for a whole-suite run was refused here ({cause}); nothing was run`
- Next, for a lead: on the asking host: correct what the cause and the text name (the project, its test command, verify.environment and qargi must be equal on both hosts; this host needs its signing key, qargi marshal key init, and for the clone a repository it can read and room in its state directory) and send the request again, or verify there; nothing was run here

## Class verify-environment

### verify-env-invalid

- Rule: The verify.environment answer is a valid declaration.
- Why: the launcher judges the declaration, so one list says what is valid; a declaration with a problem would start the suite under something other than what was written.
- Exit 1, live.
- Fields: none.
- Message: `verify.environment is not a valid declaration`
- Next, for a lead: fix the answer with qargi project set PROJECT verify.environment JSON; docs/reference/verify-environment.md has the schema
- Printed at 41 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-change-unapproved

- Rule: A change of verify.environment that loosens it takes the owner's approval, and the suite runs only under the declaration qargi last accepted.
- Why: a declaration edited by hand, or loosened without the owner, would make the suite run under a looser environment than the one approved.
- Exit 1, live.
- Fields: none.
- Message: `verify.environment differs from the declaration qargi last accepted, or the change loosens it`
- Next, for a lead: restore the answers, or change it with qargi project set PROJECT verify.environment JSON; a loosening takes a plan token and the owner's words
- Printed at 7 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-cpu-no-systemd-run

- Rule: With the cpu part on, the suite runs in a scope made by systemd-run.
- Why: the cpu quota is applied by a transient scope; without systemd-run there is none to apply.
- Exit 1, live.
- Fields: none.
- Message: `the cpu part is on and systemd-run is not on the clean PATH`
- Next, for a lead: put systemd-run on the PATH, or set cpu_quota to null; the owner may waive the part for one run with the plan token the refusal printed
- Printed at 4 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-cpu-systemd-too-old

- Rule: With the cpu part on, systemd-run is systemd 254 or newer.
- Why: an older systemd-run does not make the scope the launcher reads back.
- Exit 1, live.
- Fields: none.
- Message: `the cpu part is on and systemd-run is older than the launcher needs`
- Next, for a lead: use systemd 254 or newer, or set cpu_quota to null; the owner may waive the part for one run with the plan token the refusal printed
- Printed at 4 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-cpu-no-user-manager

- Rule: With the cpu part on, the scope is made and the launcher reports.
- Why: a scope that cannot be made, or a launcher that leaves no report, is a fault of the environment, never a test failure.
- Exit 1, live.
- Fields: none.
- Message: `the cpu part is on and the scope could not be made`
- Next, for a lead: start a user manager for this session, or set cpu_quota to null; the owner may waive the part for one run with the plan token the refusal printed
- Printed at 4 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-cpu-readback

- Rule: With the cpu part on, the launcher reads back that it is alone in a new scope below qargi-verify.slice with the declared cpu.max.
- Why: a quota that is not read back proves nothing about the run.
- Exit 1, live.
- Fields: none.
- Message: `the cpu part is on and the launcher could not read back the quota it declared`
- Next, for a lead: read what the refusal found; the owner may waive the part for one run with the plan token the refusal printed
- Printed at 8 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-signals

- Rule: The suite starts with default signal dispositions and an empty mask.
- Why: an ignored or blocked signal in the suite makes it behave unlike a fresh CI job.
- Exit 1, live.
- Fields: none.
- Message: `the suite would not start with default signal dispositions and an empty mask`
- Next, for a lead: start qargi from a shell that ignores and blocks no signal, or have the owner waive the part for one run with the plan token the refusal printed
- Printed at 6 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-fds

- Rule: The suite starts with only the descriptors the declaration allows.
- Why: a descriptor inherited from the caller is state the suite should not see.
- Exit 1, live.
- Fields: none.
- Message: `the suite would not start with only the descriptors the declaration allows`
- Next, for a lead: start qargi without extra open descriptors, or have the owner waive the part for one run with the plan token the refusal printed
- Printed at 17 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-tty

- Rule: The suite runs in a session of its own with no terminal.
- Why: a controlling terminal or a terminal descriptor changes what a test sees; a hosted runner has none.
- Exit 1, live.
- Fields: none.
- Message: `the suite would not run in a session of its own with no terminal`
- Next, for a lead: start the verify from a session that can make its own, or have the owner waive the part for one run with the plan token the refusal printed
- Printed at 8 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-no-log

- Rule: With verify.environment on, the suite's output goes to a log and never to a terminal, and the launcher's reports have a directory.
- Why: the output cannot go to a terminal (the tty part), and a run that cannot keep its reports cannot be recorded; under a waiver the claim of its token comes first, so the token is spent, an audit line is written, and the second sentence of the message (when a waiver is in use) says so.
- Exit 1, live.
- Fields: none.
- Message: `the suite log or the directory for the launcher's reports cannot be made`
- Next, for a lead: make the state directory writable, then run the verb again; nothing was run or recorded
- Printed at 2 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-waive-unapproved

- Rule: A waiver of a part stands on the plan token of a refusal of exactly those parts at this head and on the owner's words.
- Why: a waiver loosens the environment for one run, so it is the owner's, for the refusal that was shown.
- Exit 1, live.
- Fields: none.
- Message: `the waiver lacks the token of a refusal of exactly these parts at this head, or the owner's words`
- Next, for a lead: run the verb without --waive-environment, read the refusal, and give the owner its plan token; apply the waiver only with --approved and the owner's own words
- Printed at 4 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-waive-unknown

- Rule: --waive-environment names parts of verify.environment that are on and can fail.
- Why: a waiver of a part that is off, that cannot fail or that does not exist waives nothing.
- Exit 1, live.
- Fields: none.
- Message: `--waive-environment names a part that is off, cannot fail or does not exist`
- Next, for a lead: name only the parts the refusal listed: signals, fds, tty or cpu, and only those that are on
- Printed at 5 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-waive-used

- Rule: A waiver token is good for one run at its head.
- Why: a second run under the same words would be a waiver the owner did not give for it.
- Exit 1, live.
- Fields: none.
- Message: `the token of this waiver was already used for a run at this head`
- Next, for a lead: a waiver is good for one run: refuse again at this head to get the next token, and show it to the owner
- Printed at 3 sites; [verify.environment](verify-environment.md) describes them.

### verify-env-waiver-dir

- Rule: A waiver is claimed in a directory of the state, with a count of the tokens used at the head, before the run starts.
- Why: a waiver that cannot be claimed or counted could not be told from a new one, so a spent token could be used again.
- Exit 1, live.
- Fields: none.
- Message: `the directory of the waivers, a claim or the count of the tokens used cannot be made, kept or read`
- Next, for a lead: make the state directory writable and remove a damaged count file by hand; nothing was run or recorded
- Printed at 4 sites; [verify.environment](verify-environment.md) describes them.
