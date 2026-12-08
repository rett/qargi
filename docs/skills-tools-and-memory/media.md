# Media and medium packs

qargi governs code through one chain: a member returns patches, the lead re-runs the check itself, merges into a feature, runs the whole suite and releases with your approval. A **medium** is a kind of output beside code, such as the text and spec of a storybook. It is an added attribute of a task, and the code chain stays exactly as it is: a medium never changes how `review check`, `review apply`, a feature or a release work, and a task without a medium runs `local prepare` and `local verify` exactly as before (a task with one adds the section and the check described in [A medium task](#a-medium-task)).

A **medium pack** describes one medium as data: how it is produced, which evidence decides it, how you review it and what may leave the machine. This page describes the format, its validator, the read-only verbs, the task attribute `--medium` and the judge of the first stage. In this stage a medium is text that goes through the patch chain unchanged (mode `patch`): there is no generator call, no spend and no binary file yet, and a judge runs as a read-only review that you start.

- [The three states](#the-three-states)
- [The pack](#the-pack)
- [medium.json](#mediumjson)
- [The checks](#the-checks)
- [What a pack can never do](#what-a-pack-can-never-do)
- [The verbs](#the-verbs)
- [Judges](#judges)
- [The storybook medium](#the-storybook-medium)
- [A medium task](#a-medium-task)
- [What comes later](#what-comes-later)

## The three states

An item of a medium reaches three states, each bound to the exact bytes it was decided on, and they are never merged into one:

| State | What it means | Who decides |
|---|---|---|
| **checked** | every mechanical check that gates ran and its exit status said pass | the check (`qargi medium check`) |
| **judged** | a pinned judge scored the item against a pinned rubric; a score below the medium's threshold blocks the item from reaching you | a judge, which may block an item and never accept it (`qargi medium judge`, then `judge-record`) |
| **accepted** | you accept the item, by plan token and your own words, over the list of its hashes | you, and only you (a later stage) |

The word that the lead's re-run of a code check earns is not used for a medium: a medium's output is checked, judged or accepted, and qargi says which. `qargi medium check` prints `state: checked` or `state: not checked`, then `judged: no` and `accepted: no`; its document has the three as separate fields. A judge's record is kept apart, and says `judged: pass`, `judged: block` or `judged: uncalibrated` ([Judges](#judges)).

## The pack

A medium pack is a directory in the pack library, `QARGI_CONF/packs/media/NAME/`, as a skill is `QARGI_CONF/packs/skills/NAME/`. Its record (`.pack.json`) holds its approval: the content hash of its files, the executable files included, so a changed file or a changed executable bit is drift. Names are unique across skills, tools and media; `qargi packs seed` refuses a `packs/baseline.json` that names a pack twice, of one kind or of two, before it plans anything. In this stage a medium enters the library only through `qargi packs seed` (the media qargi ships, listed in `packs/baseline.json` with `kind` `medium` and kept under `packs/media/`); `import`, `seal` and `link` of a medium are a later stage.

| File | What it holds |
|---|---|
| `medium.json` | the declaration, below |
| `spec.schema.json` | the shape of the production spec a member writes (for a storybook, `book.json`) |
| `rubrics/ID/rubric.md` | the criteria a judge scores, its scale and what blocks |
| `rubrics/ID/judge-prompt.md` | the judge's fixed prompt |
| `rubrics/ID/anchors/*.json` | known items with the verdict a judge must give them: `{expect: pass or block, why, item}`, the item a spec the schema accepts |
| `checks/NAME` | optional executables, each a declared check |
| `review/template` | how an item is shown to you: plain text with `{{field}}` placeholders, no markup and no address |

Nothing else may be in a medium pack: a stray file, a symbolic link, a special file, a file with a second name or an empty directory is refused.

The validator reads `medium.json` and `spec.schema.json` with one subset of JSON Schema: `type`, `enum`, `const`, `pattern`, `required`, `properties`, `additionalProperties` (false or a schema), `items`, `minItems`, `maxItems`, `uniqueItems`, `minLength`, `maxLength`, `minimum`, `maximum`, a local `$ref` to `$defs`, and the annotations `$schema`, `$id`, `title`, `description` and `$comment`. A spec schema that uses any other keyword is refused, so a schema never promises more than the validator checks. Beside a `$ref` only `$defs` and the annotations may stand: a validation keyword there (a `minLength` beside a reference to a schema with its own) is refused, as the validator reads the one schema the reference names. The schema of `medium.json` itself is `lib/medium-schema.json`.

A field of the spec is named by a path: names joined by dots, with `[]` after a name for each item of its array, so `pages[].text` is the text of every page. The egress list, the review fields, the parameters of the checks and the placeholders of the review template name fields this way, and each must be a field of the spec schema.

## medium.json

Unknown fields are refused at every level.

| Field | What it says |
|---|---|
| `schema` | `1` |
| `name`, `version`, `description` | the pack's name (its directory's), a version `X.Y.Z` and one sentence |
| `media_types` | the media types the medium produces (`application/json`) |
| `produce` | `mode` (`patch`: the output is text through the patch chain; `render`: a spec rendered on the trusted side, a later stage), `modality` (`text`, `image`, `audio`), `requires_skills` (pack names), `roles` (of `build`, `write`, `review`, `test`) and `spec`, the file name of the production spec |
| `generator_needs` | with mode `render` only, and required there: the modality, the `unit` the trusted side counts (`calls`, `images`, `characters`, `seconds`) and `constraints`, an empty object in this stage, which defines no constraint and refuses any field in it; never a model, a price or a cap |
| `evidence` | `hashes` (`sha256`), `checks` (below), `provenance` (`embedded` `preserve` or `none`, `sidecar` `required` or `none`, `signature` `off` or `ssh`), `previews` and `judges`: each with its `rubric`, `criteria` (the names of what the judge scores, each on the scale, as the judge prompt names them), `scale` (low and high), `anchors_pass_rate` (the share of anchors, in percent, the judge must reproduce before its scores count: in this stage always `100`, as `judge-record` counts a score only when every anchor got its verdict; any other value is refused, so the pack never declares a rate the runner does not apply), `independence` and `blocks_below` |
| `review` | the spec `fields` you see, the `decisions` you can make (`accept`, `reject`, `redo`) and `template` (`review/template`) |
| `acceptance` | `by` is always `owner`; `grain` (`single` or `set`) and `requires`, the states an item reaches before you are asked |
| `egress` | `allowed`, the spec fields that may leave the machine in a later stage; `judge`, optional, the spec fields a judge may receive (a field names itself and every field below it; absent or empty: no hosted judge, see [Judges](#judges)); and `everything_else: stays` |
| `rights` | `terms_ref` and `terms_date` (the generator's terms and their date, null while there is none), `record` (what is recorded per item) and `consent_required_for` (`voice-reference`, `likeness`) |

A judge needs a rubric directory with `rubric.md`, `judge-prompt.md` and anchors of both verdicts, at least one `pass` and one `block`, each of whose items the spec schema accepts, and a judge prompt that names each of its criteria by the word `criteria` gives it. A rubric no judge names is refused.

## The checks

`qargi medium check NAME SPEC_FILE` reads the spec file once, by descriptor, each part of its path opened without following a link: a symbolic link anywhere in the path, a file with a second name (a hard link), anything but a regular file and a file over 1 MiB are refused before a byte of it is read (name a file behind a linked directory by a path without the link, such as a relative one). The pack is read the same way, bounded by its size limit, into the private copy its checks run from. The check first checks the spec against `spec.schema.json` (the check `schema`, always first; a spec with a duplicate key, or one that is not JSON, fails it). When the schema check fails, no other check runs. Then each check `medium.json` declares runs, in its order. A check gates (its failure leaves the spec not checked) unless it says `"gate": false`; a check that does not gate reports.

The built-in checks take their parameters from `medium.json`:

| Built-in | Parameters | Passes when |
|---|---|---|
| `count` | `path` (an array), `min`, `max` | every array the path selects (`groups[].items` selects one per group) has `min` to `max` items; a path the spec does not have counts as no items |
| `words` | `path` (text), `min`, `max` | each text has `min` to `max` words |
| `derived-text` | `items` (an array of objects), `field`, `from`, `rule` | the `field` of each item is derived from its `from` by the rule: `equal` (the same characters), `normalized` (the same words, ignoring case and punctuation) or `words-of` (only words of `from`, in its order) |
| `reading-level` | `path` (text), `formula` (`flesch-kincaid-grade`), optional `min` and `max` | reports the grade of all the texts together, an estimate for English text; it gates only when the check says `"gate": true` and gives bounds |
| `names-consistent` | `names` (text), `texts` (a list of text fields) | no name is given twice, each name appears in the texts, no word is a name written in another case, and no capitalised word in the middle of a sentence is a word of a name spelled one letter apart (two for a word longer than six letters) |
| `plain-text` | optional `allow_newline` | no key or text of the spec holds a control, escape, bidirectional or invisible formatting character (a newline only when allowed). It goes by Unicode category: every control (Cc, a tab included), format (Cf: the bidirectional controls, zero width characters, the soft hyphen, the byte order mark), surrogate (Cs) and line or paragraph separator (Zl, Zp) character; the same rule holds for every text file of a pack |

An **executable check** is a file of the pack's `checks/` directory, declared as `{"name": ..., "run": "checks/NAME"}`. It always gates, takes no parameters and gets the spec file as its one argument; its exit status is to decide (0 passes, anything else fails). **In this stage an executable check is never run**: its result is `not-run`, with the reason, so the spec of a medium that declares one is not checked. A process with no network still reads and writes with your permissions: the files of your host (the state, the pack library, sign-in files), its sockets, and the copy of the pack and the spec it would be checked from. An executable check will run only under a runner that gives it the approved inputs read only, a writable scratch of its own and no other file or socket of the host, and only from a private copy of the pack that matches its approval, when the approval names the file among the pack's executables. When it runs, it runs with a minimal environment and no network (the namespace helper `unshare` and its probe are taken from `/usr/bin` and `/bin`, never from your `PATH`), only the last 4096 bytes of its output are kept (its last lines are shown), and after 60 seconds its whole process group is stopped and the check fails. The shipped storybook has built-in checks only, and they run.

## What a pack can never do

The trusted side keeps what a pack never does, and the validator refuses a key anywhere in `medium.json` or `spec.schema.json` that looks like one of them:

- **hold a credential**: a key that names an API key, a token, a secret, a password, a credential, a vault binding, authorization or a cookie, or a value that looks like a secret, in any file (`credential-field`);
- **set its own cap or price**: a key that names a cap, a budget, spending, cents, a cost or a price, or `max_units` (`own-cap`): a cap is a line of your approved plan, never of a pack;
- **accept its own output**: `acceptance.by` is always `owner`, and a key such as `auto_accept` or `accept_above` is refused (`own-acceptance`); a judge has `blocks_below` and nothing that accepts.

The refusal of a pack that breaks a rule is `medium-invalid`, with the rule: `schema`, `name`, `layout`, `entry`, `size`, `plain-text`, `credential-field`, `own-cap`, `own-acceptance`, `render-needs-generator`, `patch-has-generator`, `spec-schema`, `spec-path`, `check-name`, `check-kind`, `check-params`, `check-exec`, `undeclared-exec`, `judge-rubric`, `judge-scale`, `judge-anchors` or `review-template`. A medium whose content is not the content its record approves (`drift`), or that has no approval (`unapproved`), is refused with `medium-unapproved` before anything runs. In a member's run, `qargi medium check` of a medium that declares an executable check is refused with `medium-member-exec`, whatever configuration the run names: a member's run reads the library of a configuration the member can choose and fill (`QARGI_CONF`, or the home of its run), where the record that approves a pack vouches for itself, so only the lead's own library says which code is approved. A member reports its spec file, and the lead checks it. The three refusals are in the [refusal catalogue](../reference/refusals.md).

## The verbs

`list`, `show`, `check` and `lint` read and change nothing: no file of the library, the state or a project is written, and `check` removes its temporary directory. A member and a coordinator may run them; a member's guard refuses any other `medium` verb, the judge's verbs (below) among them, and the pack library is protected from a member's writes as it is for skills.

- `qargi medium list`: each medium of the library with its version, mode, approval and description; a pack that breaks a rule shows its approval, `invalid` and its count of findings, and none of its fields.
- `qargi medium show NAME`: what the medium produces, each check and whether it gates, the judges with their anchors, review, acceptance, egress, rights and the approval; a pack that breaks a rule shows its approval and each finding, none of its fields, and exits 1. Neither verb prints a field of a pack that breaks a rule: its declaration is not the format, and a field may hold a value the secret scan flags. No finding, of these verbs, of `lint` or of the schema check, quotes a value or a key the secret scan flags.
- `qargi medium check NAME SPEC_FILE [--json]`: the checks above. Exit 0 when the spec is checked, 1 when it is not or the pack is refused. `--json` prints the document of kind `qargi-medium-check` ([JSON output](../reference/json-output.md#the-checks-of-a-medium)).
- `qargi medium lint DIR [--name NAME]`: the validator on a pack directory before it is shipped or seeded; `FAIL FILE [RULE] text` per finding, then `medium lint: ok` or `fail`.

## Judges

A judge is advice. It scores one spec against one rubric of the medium and its result is **judged**, never checked and never accepted: a judge may block an item (a score below the rubric's `blocks_below`), and it can never accept one. Acceptance is yours. Three verbs are yours as the lead; a member's guard refuses them, and the verbs refuse a member's run themselves (exit 2).

- `qargi medium judge NAME SPEC_FILE --rubric ID --scratch DIR [--profile P] [--repo DIR] [--base BRANCH] [--producer RUNTIME]` prepares the judge. The spec is read as `check` reads it and must pass the schema step: a spec the schema refuses is never judged. The rubric, its judge prompt and its anchors are read from a private copy of the approved pack (`medium-unapproved` and `medium-invalid` as for `check`). The verb writes the **brief**: the rubric, the judge prompt, the anchors and the candidate, shuffled by a recorded seed and named `item-1`, `item-2` and so on, without labels, so the judge cannot tell an anchor from the candidate, and the closed answer schema. It prepares a read-only review run with the brief as its task, through `qargi local prepare --role review` and the DONE check `qargi review check ../out`, from the stored project's repository (`--repo`, default the work tree you are in; `--base`, default the project's `roles.review.base`, else its first long-lived branch). The key of the brief (which id is an anchor and the verdict it expects) is not written anywhere while the judge works: the order comes from a seed that is an HMAC of a random nonce under your judge salt (`STATE/media/judge/salt`, 32 random bytes made once, mode 600), and the pending file of the run (`STATE/media/judge/pending/NAME.json`, mode 600, `NAME` an HMAC of the run's path under the salt, so neither the run's name nor any path in the run names it) keeps only the pins, the nonce, the candidate's text and a commitment to the key, an HMAC of the seed and the items under the salt. `judge-record` rebuilds the key from the pending file, the salt and a private copy of the medium in your library, which must still be the pinned approved content, and records nothing unless the rebuilt key matches the commitment (a pack that moved since, or a changed pending file). The key is written only into the record, after the answer is in (its seed and order). It prints `RUN=`, the pins, how to start the run (`qargi local run RUN` for a command runtime, or the task block as for any review), and the next verb.
- `qargi local verify RUN`, once the judge has answered, as for any read-only run: it checks the run and saves its output in your state. The report counts only from there.
- `qargi medium judge-record RUN [--json]` records the answer: see below. `--json` prints the record, kind `qargi-medium-judge` ([JSON output](../reference/json-output.md#the-record-of-a-judge)).
- `qargi medium judged NAME [SPEC_SHA]` lists the records of the medium, oldest first, of one spec when `SPEC_SHA` (a hex prefix of its sha256) is given: when, the rubric and its hash, the spec, the result, the anchors that got their verdict, the model asked for, the independence and the run. It only reads.

**Egress to a judge.** The brief holds the whole candidate, and the runtime the judge runs on sends it to a hosted model: every runtime qargi dispatches to does, as none declares a model on your machine. So the candidate is data leaving the machine, and `judge` checks it against the medium's `egress.judge` before anything is prepared: a candidate with a field outside that list is refused with `medium-egress`, naming the field, and nothing is cut out of it silently. A medium that declares no `egress.judge` is never judged. Adding a field to `egress.judge` changes the pack's content, so it comes to you in the pack review as any change does; `qargi medium show NAME` prints what a judge may receive. The anchors, which the pack itself holds, go in the brief whole.

**Independence.** The judge gets the frozen bytes of the spec, the rubric, the judge prompt and the anchors, and nothing of how the spec was made: no transcript, no self-report and no score of the producer. Its run's clone is the project's base branch, as for any review. The guard is a barrier, not a sandbox: a judge running as your user could still read files of your host, so the brief tells it to judge each item from its text alone.

**What the same account cannot guarantee.** A judge's run is a process of your own user, and a process of your user can read every file you can. The salt and the pending file keep the key out of the one file that would name it, and nothing in the run points to them, but they do not make the key secret from a judge that searches your files: it can read the salt and rebuild the order, and it can read the anchors with their expected verdicts in your pack library (or in a checkout that ships the pack) and match them to the items of its brief by their text. Calibration therefore shows that a judge gave each anchor its expected verdict; it does not prove that the judge worked blind. Only a read boundary of the runtime, a sandbox or another account that cannot reach your state, your library or the producer's repository, would; qargi has none for a judge yet, and the guard refuses a member's writes into `STATE/media` but not its reads. Count a judge's result as advice from a run you trust not to search your files.

**The answer.** The judge writes its report as any review (`# Findings`, `# Checked`, a last line `verdict: accept`, which here only says the report is complete) with one fenced block marked `json`, its only fenced block, that holds one document, `{"items": [...]}`, and nothing else. When its card says its final message is the report, that message is the same report, the block under `# Findings` and `verdict: accept` its last line, so that it passes `qargi review check` as any review's. Each item has exactly `id`, `scores` (one whole number on the scale for each criterion), `verdict` (`pass`, or `block` when its lowest score is below `blocks_below`) and `evidence` (for each criterion scored below the top of the scale, at least one `{"criterion", "quote"}`, the quote copied from one text of that item). A quote is the item's own characters: the quote and the texts are compared after one normalisation, Unicode NFC, and nothing else, so no space is collapsed or trimmed and a quote cannot span two texts; it is never empty, and it holds at least 8 characters unless it is a whole text of the item (a name, for example). `judge-record` first makes sure that the report is the judge's: `RUN` must be the run `judge` prepared for this brief, by the lead's own records of it (its lifecycle identity, which is unique to one prepare, the digest of its prepared request and of the fields of its registry line that `prepare` wrote, as `judge` pinned them), a read-only review run of the pinned profile, and a run that a `qargi local verify` passed; the report is the one that verify saved of the run's output in your state, never a file at `RUN/out/report.md`, which the run can still write. Otherwise nothing is recorded. It then reads that report and refuses the answer, with `medium-judge-answer` and the rule it breaks, and records nothing, when the report holds no fenced block marked `json`, or any other fenced block as a Markdown reader shows it, of backticks or tildes and of any length (`document`), when a field is outside the schema or missing, a score is off the scale or a criterion unknown (`schema`), when an item of the brief is missing or answered twice (`items`), when a verdict does not follow from the lowest score (`verdict`), when a low score has no quote (`evidence`), or when a quote is not text of its item, character for character, or is shorter than 8 characters and no whole text (`quote`). Free text is never shown as a verdict. A refused answer is not repaired: prepare the judge again.

**Anchors.** A score counts only when every anchor got its expected verdict. Then the result is the candidate's verdict, `judged: pass` or `judged: block`; otherwise it is `judged: uncalibrated` and the candidate's score counts for nothing, neither pass nor block.

**The record.** `judge-record` appends one record to `STATE/media/judge/judged.jsonl`, the judge log: one line written by one write on a descriptor opened with `O_APPEND` under a lock on the file, and synced, as the history is written. A line is never rewritten and a run is recorded once. Every line is read against the registry file of its kind and the rules of a record (`accepted` false, `judged` one of the three results and the one its anchors and its candidate give, the counts its items hold): a log with any other line is damaged, and `judged` reports it (exit 1, the line and why) and lists nothing, and `judge-record` appends nothing to it, so a changed or partial line is never shown as a result and never stands for a run. Move a damaged log aside and look at it. The record pins the profile, the runtime and its family, the model asked for and the model the runtime reported (`unknown`: no runtime reports the model that answered yet), the hash of the rubric's directory in the approved pack, the hash of the judge prompt, the spec's sha256, the seed and order of the items, and the sha256 of the brief and of the report. It says `independence: different-family` or `same-family` when `--producer` named the runtime that produced the spec, else `unknown`; in this stage that is recorded and never refused. The last line printed is the state: `judged: pass|block|uncalibrated (anchors N/M) rubric R@HASH model X`. A member's guard refuses a write into `STATE/media`.

## The storybook medium

qargi ships one medium, `storybook` (`packs/media/storybook`): a picture book for young children, as text. `qargi packs seed` stores it in the library with the shipped skills. A member writes `book.json`, which goes through the patch chain like any text, and `qargi medium check storybook book.json` checks it.

- **The spec** (`spec.schema.json`): `title`; `audience.age_band` (`0-2`, `3-5`, `6-8` or `9-12`); `names`, which must be `fictional`: every name in the book is invented, and a book that names a real person is not this medium, because its text would leave the machine under an egress rule only you can give; `characters`, each with a `name` and a `description`; and `pages`, each with its `text`, the `illustration_brief` of its picture and its `narration_text`.
- **The checks**: 2 to 16 pages (`page-count`); 1 to 60 words of text on each page (`words-per-page`); the narration of each page says the words of its text, case and punctuation aside (`narration`, rule `normalized`); the reading level of the text, reported and never a gate (`reading-level`); each character named in the book and spelled as the sheet spells it, in the text, the briefs and the narration (`character-names`); and no control, bidirectional or invisible formatting character, a newline included (`plain-text`).
- **The judge**: the rubric `age-fit-continuity` scores the criteria `age_fit` and `continuity` from 1 to 5, and a book scored below 3 is blocked (`qargi medium judge storybook book.json --rubric age-fit-continuity --scratch DIR`). Its anchors are two books a judge must pass and two it must block: one whose words are far beyond its age band, and one whose fox becomes a bear. Both of these pass every mechanical check, which is why a judge is needed and why its scores count only once it reproduces the anchors.
- **Review, acceptance, egress and rights**: you see the title, the age band, the characters and every page; you accept the book as a set, once it is checked and judged; only the illustration briefs and the narration may leave the machine in a later stage, everything else stays; a judge may receive the whole book, the title, the age band, the `names` marker, the characters and every page's text, illustration brief and narration (`egress.judge`), as age fit needs the title, the audience and the text and continuity needs the characters and every page with its pictures: this is an egress of its own, to the hosted model of the judge's runtime, which you see in the pack review; each item records the generator's terms and their date (none yet), and a reference voice or a likeness needs a consent record.

## A medium task

`qargi local prepare ... --task-file F --done CMD --medium NAME` makes a task of a medium. It is an added attribute: the run is the run `prepare` always makes (a clone, a task block, a report and patches in OUT), and the member's work reaches you through the patch chain unchanged. `--medium` needs `--task-file`, since the section it adds lives in the task block.

Before anything is made, `prepare` reads the medium from your library, bound to its approval as `qargi medium check` reads it, and refuses (exit 1, nothing made or registered):

- `medium-unknown`: no medium of that name in the library (`qargi medium list`);
- `medium-unapproved`: the medium has no approval, or its content is not the content its record approves (`drift`), or it breaks a rule of the format (`medium-invalid`);
- `medium-role`: the task's role is not one of the medium's `produce.roles` (the storybook is written by role `write`);
- `medium-mode`: the medium is made by mode `render`, which is not built yet. Only mode `patch`, text that goes through the chain, is.

The task block then holds a `MEDIUM` section, between the paths and the card, and `prepare` prints `MEDIUM=NAME VERSION CONTENT_HASH`:

- the name, the version and the content hash of the medium;
- the spec path: the member writes the spec as text in its clone at the path `medium.json` names (`book.json` for the storybook), commits it with its change and names it in its report;
- the spec schema: a copy of the medium's `spec.schema.json` is placed in the run at `RUN/medium/spec.schema.json`, where the member reads it;
- the mechanical checks that will run on the spec, in order, and which of them gate and which only report;
- the egress rule: which fields may leave the machine later, and that every other field stays;
- the words for the states: **checked**, **judged**, **accepted**, and no other. The word a code check earns is not used for a medium;
- the skills the medium requires (`requires_skills`), listed, with a warning when the role of the run is not linked to one of them (`qargi skill effective PROJECT ROLE`), on `prepare`'s standard error and in the section. Nothing here changes how a member receives its skills: qargi lists and warns, and linking a skill stays your decision.

The registry line of the run records the medium and its content hash (`medium`, `medium_content`).

`qargi local verify RUN` of such a run does what it does for any run, and before it records anything runs the checks of `qargi medium check NAME SPEC` on the spec as the run's returned series holds it, bound to the content hash recorded at `prepare`. The series is the patches of `OUT/patches`, copied once and applied on the run's base commit as `review apply` applies them, in a throw-away clone of the repository your registry names for the run; the spec is the regular file at the medium's spec path in the tip of that series, the bytes `review apply` would apply, never a file of the run's work tree. A series without the spec, a spec there that is not a regular file, and a work tree whose spec differs from the series' are not checked; once the output is saved, its patches must be the series that was checked, else the verify fails and records nothing. The medium is read once, by descriptor, into a private copy, whose content hash must be the recorded one and whose approval must hold, and the lint and every check run from that copy, so a pack that takes the library's place while verify runs decides nothing. The output of the check follows the lines about refs, with a line `medium series: sha256 DIGEST of N patch(es), applied on BASE: tip TIP`, and ends with one line, `medium check: NAME: checked (spec book.json, medium content HASH)` or `medium check: NAME: not checked`. A spec that is not checked fails the verify (exit 1) as a failing gate does, and nothing is recorded: a failing mechanical check, a series that has no spec file or one that is not a plain regular file, and a medium whose content moved since `prepare` (prepare the task again). `checked` is all that this says: the spec is not judged, and it is not accepted. The patch that carries the spec is then read by `review check` and applied by `review apply`, as for any text, and what they apply is what was checked. A run without `--medium`, and a saved copy (`verify --saved`), run no medium check.

## What comes later

The later stages are each a task of their own, and none changes the code chain: the import, seal and link of a medium; images and voice with a content-addressed store and a small pointer file in git for each binary; a render on the lead's side with a unit cap in your approved plan and a ledger; a judge whose runtime reports the model that answered; a review page and acceptance by your token over the hashes.
