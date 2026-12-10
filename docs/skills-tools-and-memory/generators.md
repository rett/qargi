# Generator packs

A [medium](media.md) says what is produced and how it is checked. A **generator pack** says what produces it: one media service (an image, speech, audio or text model behind an API) described as data. It holds what a lead and you need to know before anything is spent: where the service is called, which unit of its use is counted, what its list prices are, what its terms let you do with the output and what you may not send it.

A generator is not a runtime. An image or voice model hosts no agent, so it has no tier and no effort, and it is not a runtime pack of the provider library. A generator is data and nothing more: qargi makes no call and holds no credential. The paid call is made by a render broker, which holds the provider's key and meters each call under an envelope you sign; qargi's gate builds the request from a medium's item, checks it against the generator's typed request fields and its derivation of units, and verifies what the broker returns ([Rendering through the broker](rendering.md)).

- [The pack](#the-pack)
- [generator.json](#generatorjson)
- [Schema 2 and the broker rules](#schema-2-and-the-broker-rules)
- [What a generator can never do](#what-a-generator-can-never-do)
- [The verbs](#the-verbs)
- [The shipped generators](#the-shipped-generators)
- [What comes later](#what-comes-later)

## The pack

A generator pack is a directory of the pack library, `QARGI_CONF/packs/generators/NAME/`, as a medium is `QARGI_CONF/packs/media/NAME/`. It holds `generator.json` and nothing else: a stray file, an executable file, a symbolic link, a file with a second name or an empty directory is refused. Its record (`.pack.json`) holds its approval, the content hash of its files, so a changed file is drift. Names are unique across skills, tools, media and generators. In this stage a generator enters the library only through `qargi packs seed` (the generators qargi ships, listed in `packs/baseline.json` with `kind` `generator` and kept under `packs/generators/`); `import`, `seal` and `link` of a generator are a later stage. An answers archive does not carry one either: `qargi export` leaves `packs/generators/` out with a note, and `qargi import` never restores, changes or removes a generator, whatever the archive's record of it approves ([Export and import](../install-and-upgrade/README.md#export-and-import)). The seed plan shows each as `add generator NAME (content HASH)`.

## generator.json

The schema is `lib/generator-schema.json`, read with the same subset of JSON Schema as a medium's. It is **schema 2**. Unknown fields are refused at every level. Schema 1 is retired: a pack at schema 1 is refused, with a message that says to move it to schema 2 (qargi keeps no legacy form), and a pack moves by setting `schema` to 2, adding `credential.kind` and, when the render broker has rules for its service, the fields of [the broker rules](#schema-2-and-the-broker-rules).

| Field | What it says |
|---|---|
| `schema`, `name`, `version`, `description` | `2`, the pack's name (its directory's), a version `X.Y.Z` and one sentence |
| `rules` | optional: `generator-rules/1`, the version of the broker pack rules the pack is written for (see below). A pack without it carries none of the rule fields |
| `modality` | `image`, `speech`, `audio` or `text` |
| `service` | `vendor`, `hosts` (the API base hosts, each an exact lowercase hostname: no scheme, port, path, wildcard or address; the render calls these and no other), `regions`, optional `notes` and, with rules, `download_hosts` (the exact hosts a result is fetched from; an empty list says none was verified) |
| `models` | each with its `id`, `verified_on` (the date a real call answered with that id, `null` until then) and `source` (an address and the date it was read), and an optional `note`. A null date says the id is a name read from the vendor's pages |
| `units` | `enforced`, the unit the lead's meter counts and a cap is written in (`image`, `character`, `second` or `token`), and `worst_case`, how the worst case of one request is computed from its parameters before the call: a `formula` with the fields that bound it. `per_image` needs `images_per_request`, `per_character` needs `characters_per_request`, `per_second` needs `seconds_per_request` and `per_million_tokens` needs `input_tokens` (`counted-before-call`) and `max_output_tokens`. With rules, also `max_per_request` and `derivation` |
| `price_table` | `currency`, `as_of`, `source`, `estimate_only` (always `true`), `list_prices` (each a named price and an amount as a decimal text) and optional `promotions`, each with its end date |
| `usage_report` | `fields`, the fields of the service's answer that report usage or cost (a path, whether it reports `usage` or `cost`, its unit, whether it may be null or absent), `reports_money` and `source` |
| `limits` | `concurrency`, `rate`, `max_references`, `output_formats`, `max_size`, optionally `result_lifetime_seconds`, and `sources`. A value nobody read is `null`, never a guess. With rules, also `media_types` (the media type of each output format), `max_mp_tier` and `max_output_bytes` |
| `request`, `usage`, `operation`, `zero_charge`, `transport` | with rules only: the body of a request, what the ready answer reports, the submit-poll-fetch operation, the zero-charge rule and the transport (see below) |
| `credential` | `credential_ref`, a name and nothing else, and `kind`, the kind of credential the service takes (`api-key`; the broker rules read no other) |
| `provenance` | `c2pa_expected` (whether embedded content credentials are expected in the output), `watermark` (`none`, `invisible-pixel`, `synthid` or `other`), an optional `note` and `sources` |
| `terms` | `commercial_use`, `training_licence` (what the vendor may do with what you send and with what comes back), `opt_out`, `children_content` and `required_disclosure`, each with a summary and its `sources` |
| `rights_decision` | `decision` (`go`, `conditional` or `no-go`), `conditions` and `decided_on` |
| `record_per_item` | what the render records for each item it makes. It always includes `plan_tier`, `terms_accessed` and `model_id`: a book may be published or sold, so each item records the terms it was made under and the plan tier of the account |
| `egress` | `receives`, the parts of a request the service receives (`prompt`, `reference_images`, `style_reference`, `seed`, `size`, `output_format`, `text`, `voice_id`), and `everything_else: stays` |

Every source is an address and the date the page was read, never one without the other, and an address has no user, query or fragment: a source is a page to read, never a place that carries a key.

**The price table is an estimate.** It is a list price read on a date, which the vendor can change. It never says what a call cost, and it never sets a cap: a cap is written in the unit the generator enforces (images, characters, seconds or tokens) in your approved plan, and cents are only an estimate from this table. A promotion is noted with its end date and is never in the estimate. When a service reports no money in its answer (`reports_money` false), the cents stay an estimate after the call as well.

**The worst case.** A formula says how to bound one request from its parameters, so that a render can reserve its worst case before the call. For tokens the input is counted before the call, and `max_output_tokens` is a ceiling the pack declares: the render refuses a request whose parameters could exceed it.

The validator also holds the fields to each other (and, with rules, to the rules, above). The enforced unit must be one the modality has, and its formula must be the one that unit goes with; the formula's fields must be present and no other formula's; the price table must hold the lines the formula prices a request with, each once; a `no-go` or a `conditional` decision names its conditions; a decision of `go` does not stand on terms that say commercial use is `no`, and terms that say `no` make the decision `no-go`.

## Schema 2 and the broker rules

The render broker prices, bounds and settles a request from the pack, not from anything the request says, so schema 2 adds the fields it needs and names the rules they follow: `rules: "generator-rules/1"`. A pack carries no qualification state: only an owner-signed qualification record establishes that the facts it states about a service hold, and a pack that states them is a claim until then.

**What a pack with rules carries.** `rules` and every field below; a pack without `rules` carries none of them, and the validator refuses one that does.

| Rule | Kind | What the pack states |
|---|---|---|
| `units.derivation` | `per-image-tier/1` | `count_field`, `width_field`, `height_field` and `tier_pixels`: the units are, for each image, `ceil(width x height / tier_pixels)`, in checked integer arithmetic. `units.max_per_request` bounds one request |
| `request` | `json-object/1` | `fields`, the body fields by name, each `{type, required, params}`; `format_field`, the enum that names the output format; `reference_fields`, the references fields, each once |
| `usage` | `fields-at-phase/1` | `fields`, each with a `role` (`cost` in `credits`, `output-megapixels` in `megapixels`), a `path` in the answer and `authoritative_phase` (`ready`); `credits_per_unit`; `output_mp_pixels` and `output_mp_decimals`, the definition of the output megapixels |
| `operation` | `submit-poll-fetch/1` | the paths of the job id, the polling address, the status and the result addresses; the `pending` values and the `ready` value; `job_id_encoding` (`rfc3986-query-value/1`); `failed_billing` (`unknown`) |
| `zero_charge` | `status-and-field/1` | the refusals known to have cost nothing: an HTTP `status`, a `body_path` and the value it `equals` |
| `transport` | | `submit`, `poll` and `fetch`: `POST`, `GET` and `GET`, `redirects: refuse`, `client_retries: 0`, the name of the header that carries the credential for a submit and a poll (never a value) and none (`null`) for a fetch, the `path` of a submit and a poll and the `query_name` of the job id in a poll |

Beside them the pack states `service.download_hosts`, `limits.media_types`, `limits.max_mp_tier`, `limits.max_output_bytes` and `credential.kind`.

**The typed request fields.** A field's `type` is `string`, `integer`, `enum` or `references`, and each type has a closed set of parameters: a parameter outside it, or one missing, is refused.

| Type | Parameters |
|---|---|
| `string` | `min_length` and `max_length`, whole numbers with `min_length` at most `max_length` |
| `integer` | `minimum` and `maximum`, with `minimum` at most `maximum`, and optionally `multiple_of` of at least 1 |
| `enum` | `values`, a non-empty list of unique strings |
| `references` | `max_items` of at least 0, `max_item_bytes` of at least 1 and `media_types`, a media type mapped to 1 to 16 bytes of lowercase hex magic |

**What the validator checks beyond the shape.** An unsupported rules version, rule kind, field type or parameter is refused with the code `PACK_UNSUPPORTED` in the finding, the code the broker answers a pack it cannot run with. The rule is `rules`, and each of these is `PACK_UNSUPPORTED`:

- every integer that is a parameter, a bound or a figure is within 2^53-1 (the largest the wire carries);
- the derivation's count, width and height fields are required integer fields with a `minimum` of at least 1, and the count field's `maximum` is at most `units.max_per_request`;
- `format_field` is a required enum field whose values lie within `limits.output_formats`;
- each entry of `reference_fields` is a references field, and each references field appears exactly once in it, so that it counts toward the bound;
- usage roles are unique and so are paths, each role is read in its own unit and the phase is `ready`;
- every integer domain has a member (`minimum` rounded up to a multiple of `multiple_of` is at most `maximum`);
- the ready value is not among the pending values, so that the ready state is reachable;
- the largest derivable figure, `count maximum x ceil(width maximum x height maximum / tier_pixels)`, and the largest pixel products stay within 2^53-1, so that every derivation has a representable receipt;
- the transport and the operation are the ones the rules read (the methods, no redirect, no retry, no authentication on a fetch, the job id encoding, the billing of a failed job) and `credential.kind` is `api-key`.

**A pack the broker has no rules for.** `rules` is optional. A pack without it states a service and its terms, and passes the validator with a note, which `lint` prints before its verdict: `note generator.json: no broker rules: cannot be rendered through the broker`. It is a note and no failure, because the pack is true; it cannot be rendered through the broker until its rules are written and qualified. A pack with rules and no download host passes with a note as well: a result cannot be fetched through the broker until one is listed.

The fixtures of the rules, a supported pack and an unsupported one, are in `tests/fixtures/media/generator-rules/`; the tests of the validator read them.

## What a generator can never do

The validator refuses a key anywhere in `generator.json` that looks like one of these, and a value that looks like a secret anywhere:

- **hold a credential**: a key that names an API key, a token of the secret kind, a secret, a password, a vault binding, authorization, a bearer or a cookie (`credential-field`). The one reference is `credential.credential_ref`, a name the trusted side resolves; its value is never in a pack. Prices, costs and token counts are fields a generator has, and are not refused;
- **set a cap**: a key that names a cap, a budget, spending, cents, an allowance, a ceiling or `max_units` (`own-cap`). A cap is a line of your approved plan;
- **accept an output**: a key that names acceptance or approval (`own-acceptance`). Acceptance is your decision, over the hashes of the items.

The refusal of a pack that breaks a rule is `generator-invalid`, with the rule: `schema`, `rules`, `name`, `layout`, `entry`, `size`, `plain-text`, `credential-field`, `own-cap`, `own-acceptance`, `undeclared-exec`, `units`, `price-table`, `rights-decision` or `record`.

## The verbs

`list`, `show` and `lint` read and change nothing: no file of the library, the state or a project is written. A member and a coordinator may run them; a member's guard refuses any other `generator` verb, and the pack library is protected from a member's writes as it is for skills.

- `qargi generator list`: each generator of the library with its version, modality, enforced unit, rights decision, approval and description; a pack that breaks a rule shows its approval, `invalid` and its count of findings, and none of its fields.
- `qargi generator show NAME`: the service, the credential name, the models and whether each is verified, the enforced unit and its worst case, the price table printed as an estimate as of its date with its source, the usage report, the limits, the provenance, each term with its address and the date it was read, the broker rules the pack states (or that it states none), the rights decision with its conditions, what is recorded per item and what the service receives, then the approval. A pack that breaks a rule shows its approval and each finding, none of its fields, and exits 1.
- `qargi generator lint DIR [--name NAME]`: the validator on a pack directory before it is shipped or seeded; `FAIL FILE [RULE] text` per finding, then `generator lint: ok` or `fail`, and the refusal `generator-invalid` for the first finding. A pack that passes prints a `note generator.json: ...` line before `ok` when it cannot be rendered through the broker (no rules, or no download host).

## The shipped generators

qargi ships two generators for the first comparison of illustrations. Both were written on 2026-12-08 from the vendors' pages and terms as they stood on that date; a model is `verified_on: null` because no real call has been made, and the figures are to be read again before a render relies on them.

| Generator | Service | Unit and estimate | Rights decision |
|---|---|---|---|
| `flux-3-1` | FLUX 3.1 Quality of Black Forest Labs, about 1 megapixel, up to 10 reference images, 24 concurrent requests, a prepaid balance that answers 402 at zero. It carries `generator-rules/1`: its rules are those of the broker's supported fixture, with the bounds narrowed to the one image of one tier its price covers, and no download host, because none was verified | image; an estimate of 0.030 USD an image at list price, with a promotion through 2026-12-17 noted and not used | **conditional**: the licence of each reference must cover its upload and the vendor's perpetual training licence over inputs and outputs, no upload may relate to a real person under 18, the content credentials are kept and a store's disclosure is made |
| `gpt-image-2-6-flare` | GPT-Image-2.6 Flare of OpenAI. It carries no broker rules, so it cannot be rendered through the broker | token; 5 USD for a million text input tokens, 8 for image input and 30 for image output at list price, the usage of an answer in its `usage` field | **go**: the generated art is disclosed in the book and in shared promotions, references are cleared, and a contract that needs no training of any kind, the safety-classifier use included, is confirmed with the account |

Both carry C2PA content credentials (the first an invisible watermark, the second SynthID). For FLUX the hosts of the regional endpoints and of the result files were not verified and are not listed; for the Flare the output ceiling of the worst case is a figure the pack declares, not one the vendor publishes, and the first real call is to confirm it. The pack says so in its own notes.

Each item a render makes records the terms it was made under, the date they were read and the plan tier of the account, because a book may be published or sold: the same text of a book can need another rights decision when the generator, the plan tier or the store changes.

## What comes later

The transport to the render broker ([Rendering through the broker](rendering.md)), which holds the credential a generator names and the meter, once it is agreed; the import, seal and link of a generator; the choice of a generator for each modality in the project's answers; and a medium's `generator_needs` matched against a generator. None of them changes the code chain, and none is in this stage.
