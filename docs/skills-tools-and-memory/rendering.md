# Rendering through the broker

A [medium](media.md) whose spec is text can still have items that are images: the illustration of each page of a storybook, for example. The image is made by a paid service, described by a [generator pack](generators.md), and qargi never calls that service itself. A **render broker** does: a separate service, under an account of its own, that holds the provider's API key and the one meter of what is spent. qargi is the **gate** in front of it. It decides the work, signs each request with its own key, journals each render before it is first sent, and audits every receipt the broker signs. You, the owner, sign the **envelope** each render runs under: which generator and model, which unit, the caps, the bounds, the hosts and how long it is valid.

This page describes the lead's side of the render broker protocol (draft revision 18): the answers a project needs, the verbs of `qargi render`, the checks the gate makes, what happens when one fails, and where the results go. No real call is made in this stage: the transport to the broker is not agreed yet, so the broker is a command the project names, and qargi's tests drive a fake one.

- [Who holds what](#who-holds-what)
- [The answers](#the-answers)
- [The gate key and the envelope](#the-gate-key-and-the-envelope)
- [Launching an item](#launching-an-item)
- [The receipts and the checks](#the-receipts-and-the-checks)
- [Owner alerts and stops](#owner-alerts-and-stops)
- [Fetching an output](#fetching-an-output)
- [When the broker cannot be reached](#when-the-broker-cannot-be-reached)
- [The state and the guard](#the-state-and-the-guard)
- [Exit statuses](#exit-statuses)
- [What comes later](#what-comes-later)

## Who holds what

| Party | Holds | Signs |
|---|---|---|
| You, the owner | an SSH key, pinned in the project's answers as one principal and one fingerprint | the envelope, `render-envelope/1`, in the namespace `render-envelope` (and, on the broker's side, reconciliations and releases) |
| qargi, the gate | its gate key, an Ed25519 key it makes on first use, named in each envelope | `render-launch/1`, `render-status/1`, `render-receipts/1`, `render-output/1`, `render-stop/1` |
| The broker | its instance key, pinned in the project's answers; the provider's API key; the meter | `render-receipt/1` |

The broker derives the units of each request from its body, meters them and enforces the caps of the envelope. qargi keeps an intent journal, not a second meter: it declares the worst case it expects, and refuses anything the broker would refuse with a stop before it is sent.

## The answers

Two answers of the project configure the gate (`qargi project validate` checks their form). Both decide what the lead's gate trusts and runs: `render.owner` decides whose envelopes authorize spend, and `render.broker` which program the gate runs. So a change of either takes a plan token and your words: `qargi project set PROJECT render.owner VALUE` changes nothing and prints the token (`render-answer-unapproved`, exit 1), and the same command with `--plan TOKEN --approved "your words"` stores it, with your words in the audit line. A set that leaves both as stored needs no token. `project set` is the only verb that changes them: `qargi project init PROJECT --answers FILE [--force]`, `project new --url` and `project attach` store a whole answers file only when its `render.owner` and `render.broker` are the ones stored (none, when none is stored), and otherwise refuse it with the same code (`render-answer-unapproved`, exit 1) and store nothing. A member's guard refuses setting them, as it refuses the other answers the lead runs, and the verb refuses a member's run (exit 2). An answers archive (`qargi import`) never adds or changes them: the stored answers stay.

| Answer | Value |
|---|---|
| `render.owner` | `{"principal": "owner@example.org", "fingerprint": "SHA256:..."}`: the principal and the SHA256 fingerprint (as `ssh-keygen -l` prints it) of the key you sign envelopes with. An envelope signed by any other key is refused |
| `render.broker` | `{"key": "ssh-ed25519 AAAA... comment", "command": ["/usr/local/bin/render-client", "--instance", "main"], "timeout_seconds": 120}`: the broker's public key, as one `ssh-ed25519` line, which every receipt must be signed by; the argv of the command that reaches it, its first word an absolute path; and how long one request may take, 1 to 3600 seconds, 120 when absent |

The command is run once per request of the gate, as it is written: no shell reads it, no `PATH` lookup is made, and it gets a fixed environment (`PATH=/usr/bin:/bin`, `LANG` and `LC_ALL` `C.UTF-8`, `TZ=UTC`) and nothing of yours. Its standard input is the signed request as canonical JSON; its standard output is the broker's answer, which qargi reads up to a bound before anything decodes it (1 MiB, or for an output the base64 of the 256 MiB an envelope may deliver, with its frame) and then parses under the protocol's strict wire rules. A command that cannot start, exits non-zero, runs past its timeout (its whole process group is killed) or writes more than the bound is **the broker unreachable** (see [When the broker cannot be reached](#when-the-broker-cannot-be-reached)). An answer that is not strict JSON is refused by the gate's checks.

The verbs take the project from `--project NAME`, else from `QARGI_PROJECT`, else from the stored project whose repository holds the current directory.

## The gate key and the envelope

`qargi render key` prints the gate's public key line, its key id (`SHA256:...`) and the `gate_key` member an envelope names it with. The key is made on first use at `STATE/render-gate/gate_ed25519`: unencrypted OpenSSH format, mode 600, in a directory of mode 700 reached from `/` without following a link. The gate's directory is its own, not `STATE/render`: that one holds the renders a runtime loads, which `qargi packs apply` makes readable to others, and the gate refuses a directory others can read (`STATE_UNSAFE`). A key file that is a link, has a second name, is not a regular file or is open to others is refused and never read; the private part is never printed. If the key is lost or replaced, an envelope that named the old one no longer verifies: you sign a new envelope for the new key. A signature with this key does not take a constant time, so another account on the same machine that can time the gate might learn something about the key. Run the gate on a machine whose accounts you trust. The key can only ask for work inside an envelope you signed, and an envelope for a new gate key replaces it.

You write and sign the envelope (`ssh-keygen -Y sign -n render-envelope` over its canonical bytes without `signature`, the SSHSIG in its `signature` member), then give it to the gate:

- `qargi render envelope add FILE` reads the file (at most 1 MiB, by descriptor) and verifies it: the wire rules and the closed schema (`MALFORMED`), your signature, in the protocol's order (`OWNER_SIGNATURE`, `OWNER_NAMESPACE`, `OWNER_PRINCIPAL`, `OWNER_KEY`), that it names this gate's key (`GATE_KEY_MISMATCH`) and the pinned broker key (`BROKER_MISMATCH`). A verified envelope is kept in canonical form at `STATE/render-gate/envelopes/HEX/envelope.json`, `HEX` its record digest, beside its empty journal and held chain. Adding the same envelope again changes nothing.
- `qargi render envelope list` shows each envelope kept: its id, its digest, the generator, the model, the unit, when it expires and its state.
- `qargi render envelope show ENVELOPE` shows its terms (caps, bounds, hosts, validity window, credential, the price estimate, which is never a cap), its state (the head of the verified receipts, whether the envelope is stopped, a stop of the gate the broker has not acknowledged, a catch-up) and every attempt its journal holds, with the latest verified receipt of each.

Every use of a kept envelope verifies it again against the current answers. `ENVELOPE` is an envelope's id or a prefix of at least 8 hex digits of its digest.

## Launching an item

`qargi render launch ENVELOPE --medium NAME --spec FILE --item N --generator PACK` renders item N of a spec, counted from 1. Before anything is signed:

1. **The medium.** The medium is read from a private copy of the approved pack (refused when it is unknown, not approved or moved from its approval, or breaks a rule of the format) and must have a `render` section ([medium.json](media.md#mediumjson)). The spec file is read once by descriptor and must match the medium's schema and pass every built-in check that gates (`SPEC_INVALID`); a medium with an executable check is not rendered, as such a check is not run in this stage. `--item N` must be an entry of the section's `items`.
2. **The body.** The request body is built through `render.request`: each field from its spec field (the item's own field for a path through `items[]`, and only a field within `egress.allowed`) or from the pack's `const`. It is checked against the generator's typed request fields, closed as the broker checks them: a field the generator does not have (`BODY_FIELD_NOT_ALLOWED`), a required field missing, a string out of its lengths, an integer out of its range or off its step, a value not among an enum's (`BODY_INVALID`).
3. **The envelope.** Then the launch is checked as the broker would check it, in its order, so that no launch the broker refuses with a stop is sent: the generator pack and its skill-manifest/1 digest (`PACK_MISMATCH`), the model (`MODEL_NOT_ALLOWED`), the operation (`OPERATION_MISMATCH`), the endpoint (an `https` origin that is a submit host and a poll host of the envelope and a host of the pack, and the pack's submit path: `HOST_NOT_ALLOWED`), the bounds (images a call, the size tier, reference images, the output format: `BOUND_IMAGES`, `BOUND_SIZE`, `BOUND_REFERENCES`, `BOUND_FORMAT`), the unit (`UNIT_MISMATCH`), the per-call cap (`CAP_PER_CALL`) and the validity window (`ENVELOPE_EXPIRED`), and the medium's `generator_needs` (`MEDIUM_BOUNDS`) and the media types it renders: the type the generator's `limits.media_types` gives the requested format is one of the medium's `produce.output_media_types` (`MEDIUM_MEDIA_TYPE`).

A refusal here sends nothing and journals nothing (exit 1). The declared units are the worst case the pack's derivation gives (`per-image-tier/1`: each image counts `ceil(width × height / tier_pixels)`, times the images of the request), so the broker never finds them below what it derives. The launch binds the medium: its name, the skill-manifest/1 digest of the pack and the SHA-256 of the spec. Its **intent** is the same for the same item of the same spec under the same medium, generator and model; its **attempt** is new for each launch. Each output slot is named `INTENT-image-N`.

The launch is signed with the gate key and appended to the envelope's intent journal, fsynced and committed, and only then sent; the broker sees no launch the journal does not hold. The answer's receipts are verified before anything is printed (next section). For each output of a settled attempt the verb prints the `qargi render fetch` that takes it. A signed refusal of the broker, such as a reached cap of calls, exits 1 and renders nothing; an unsigned error of the broker exits 1 too.

`qargi render status ENVELOPE ATTEMPT` asks the broker for the attempt's receipts and verifies them; without an attempt it prints the gate's own state of the envelope, and reads the broker's history when a catch-up is pending.

## The receipts and the checks

Every receipt the broker returns, in an answer or in a page of its history, goes through the gate's checks in their order, and the first failure decides the code:

1. the signature by the pinned broker key (`RECEIPT_BAD_SIGNATURE`);
2. the closed schema of `render-receipt/1` and its rules by kind and status (`RECEIPT_MALFORMED`);
3. the envelope it binds (`ENVELOPE_DIGEST_MISMATCH`);
4. the sequence: a receipt the gate holds with another digest, or one that does not link to the receipt before, is a fork (`RECEIPT_FORK`); a later one is caught up from the broker's history, every page checked the same way, and a gap the history cannot fill is `RECEIPT_SEQUENCE_GAP`;
5. the journal: the launch digest, the declared body digest, the intent and the pack hash of every receipt that names an attempt (`INTENT_MISMATCH`);
6. output bytes: they rehash to the digest the latest receipt of the attempt signs for the slot (`OUTPUT_MISMATCH`), their length checked before anything is decoded.

The gate takes the envelope's state from the latest verified receipt, so a stop of the broker, and an owner's reopening, are what it sees. A gap the history cannot fill now (the broker cannot be reached) is not a failure: the gate keeps it, sends no launch and takes no output until it is filled (exit 75).

## Owner alerts and stops

When a check fails, the gate journals a `render-stop/1` with the code and the offending sequence (null when that is not a valid sequence), sends it to the broker, and the verb prints an **owner alert** on standard error and exits 4:

```
qargi: OWNER ALERT: a check of the render gate failed
qargi:   envelope: renv-0001 sha256:9117...
qargi:   code: OUTPUT_MISMATCH
qargi:   sequence: none (not a valid sequence)
qargi:   held head: 3
qargi:   render-stop/1: sent and acknowledged by the broker
qargi:   what now: ...
```

The same event is written to the audit log as the line `render-alert` (the verb, the envelope, the code, the sequence, the head and whether the stop was acknowledged). Nothing that failed a check is taken: no receipt, no byte. Until the broker acknowledges the stop with a stop receipt of the same code, sequence and evidence, the gate sends no launch and no retransmission under the envelope (`LAUNCH_REFUSED`); once it has, the envelope is stopped (`ENVELOPE_STOPPED`), and only you lift it, with a reconciliation the broker takes.

`qargi render stop ENVELOPE` sends the gate's stops the broker has not acknowledged, each the exact record journaled (after an alert whose stop could not be delivered). When there is none and the envelope is not stopped yet, it raises a stop of its own, the code `OWNER_REQUESTED` at the held head: journaled first, so no launch follows it, then sent. An audit line `render-stop` records it.

## Fetching an output

`qargi render fetch ENVELOPE ATTEMPT SLOT --to DIR` asks for a slot only when a verified receipt publishes it (`OUTPUT_UNKNOWN` otherwise), and the gate releases the bytes only when they match that receipt (an owner alert otherwise). The bytes are then imported into the [artifact store](artifacts.md) as `qargi artifact import` does: they must parse as their media type, and they are kept by their SHA-256. Two files are written into DIR, which must exist and is not followed when it is a link:

- `SLOT.EXT.production.json`, the **production record** (kind `qargi-render-production`, [JSON output](../reference/json-output.md#a-production-record)): the envelope, the attempt, its intent and launch digest, the sequence and digest of the receipt that publishes the slot, the slot, the output's SHA-256, size and media type, the generator pack, its digest and the model, and the medium with the spec's SHA-256. Every field is one the gate verified, and the record holds no time and no path, so the same output fetched again gives the same bytes.
- `SLOT.EXT.pointer.json`, the [pointer](artifacts.md#the-pointer): the item's path relative to the repository that holds DIR, its SHA-256, size and media type, and `production_record_sha256`, the SHA-256 of the record's bytes.

Neither file is written over another file; one that holds the same bytes already is left as it is (`present`). Commit both; the image stays in the store, and `qargi artifact check` checks the pointer against it. An audit line `render-fetch` records each fetch.

## When the broker cannot be reached

Renders wait; there is no fallback key and no local broker. A launch whose broker cannot be reached stays journaled (exit 75), and `qargi render retransmit ENVELOPE ATTEMPT` sends it again later, the exact signed record, byte for byte: the broker answers a launch it has seen with its stored receipt and never runs it twice. A journal line that a crash left before it was committed is made durable before it is sent. A retransmission is refused as a launch is, while a stop is not acknowledged, a catch-up is pending or the envelope is stopped.

## The state and the guard

| Path | What it holds |
|---|---|
| `STATE/render-gate/gate_ed25519` | the gate's private key (mode 600) |
| `STATE/render-gate/envelopes/HEX/envelope.json` | a kept envelope, in canonical form |
| `STATE/render-gate/envelopes/HEX/journal.jsonl`, `journal.head` | the envelope's intent journal: each launch before it is first sent, each stop the gate raised, their acknowledgements, the heads it verified and the gaps it knows of, chained by digest and committed by count |
| `STATE/render-gate/envelopes/HEX/held.json` | the receipts verified so far, each signature checked again on reading |

Any of these that cannot be read exactly as expected refuses the envelope (`STATE_CORRUPT`, `JOURNAL_CORRUPT`, `STATE_UNSAFE`): the gate neither sends nor verifies. Every verb of `qargi render` is the lead's: a member's guard refuses them, and `lib/render_verbs.py` and `lib/render_adapter.py` run by name, and the verbs refuse a member's run themselves (exit 2). The guard seals `STATE/render-gate` against a member's reads and writes ([Media and medium packs](media.md#the-verbs)).

## Exit statuses

| Exit | Meaning |
|---|---|
| 0 | done |
| 1 | refused: nothing was sent, or the broker refused (a signed refusal, an unsigned error), or a stop is not yet acknowledged |
| 2 | a usage error, or a member's run |
| 4 | an owner alert: a check of the gate failed |
| 70 | a document that breaks its registry file (nothing is written) |
| 75 | the broker cannot be reached, a catch-up waits on it, or a launch or retransmission was answered with no verified receipt of its attempt (a `{}`, or receipts of other attempts only): the work waits, and `qargi render status` or `retransmit` asks again |

## What comes later

The transport to the broker, once it is agreed, in place of the command; the owner's records on the broker's side (reconciliation, release, job lookup) as verbs of yours; a render of a whole spec, item after item, with its plan and your approval; and acceptance of the rendered items by your token over their hashes. None of them changes the code chain.
