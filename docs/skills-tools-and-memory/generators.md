# Generator packs

A [medium](media.md) says what is produced and how it is checked. A **generator pack** says what produces it: one media service (an image, speech, audio or text model behind an API) described as data. It holds what a lead and you need to know before anything is spent: where the service is called, which unit of its use is counted, what its list prices are, what its terms let you do with the output and what you may not send it.

A generator is not a runtime. An image or voice model hosts no agent, so it has no tier and no effort, and it is not a runtime pack of the provider library. In this stage a generator is data and nothing more: no call is made, no credential is held and nothing is rendered or spent. The paid call is a render on the lead's side, with a cap in your approved plan, and it is a later stage.

- [The pack](#the-pack)
- [generator.json](#generatorjson)
- [What a generator can never do](#what-a-generator-can-never-do)
- [The verbs](#the-verbs)
- [The shipped generators](#the-shipped-generators)
- [What comes later](#what-comes-later)

## The pack

A generator pack is a directory of the pack library, `QARGI_CONF/packs/generators/NAME/`, as a medium is `QARGI_CONF/packs/media/NAME/`. It holds `generator.json` and nothing else: a stray file, an executable file, a symbolic link, a file with a second name or an empty directory is refused. Its record (`.pack.json`) holds its approval, the content hash of its files, so a changed file is drift. Names are unique across skills, tools, media and generators. In this stage a generator enters the library only through `qargi packs seed` (the generators qargi ships, listed in `packs/baseline.json` with `kind` `generator` and kept under `packs/generators/`); `import`, `seal` and `link` of a generator are a later stage. The seed plan shows each as `add generator NAME (content HASH)`.

## generator.json

The schema is `lib/generator-schema.json`, read with the same subset of JSON Schema as a medium's. Unknown fields are refused at every level.

| Field | What it says |
|---|---|
| `schema`, `name`, `version`, `description` | `1`, the pack's name (its directory's), a version `X.Y.Z` and one sentence |
| `modality` | `image`, `speech`, `audio` or `text` |
| `service` | `vendor`, `hosts` (the API base hosts, each an exact lowercase hostname: no scheme, port, path, wildcard or address; the render calls these and no other), `regions` and optional `notes` |
| `models` | each with its `id`, `verified_on` (the date a real call answered with that id, `null` until then) and `source` (an address and the date it was read), and an optional `note`. A null date says the id is a name read from the vendor's pages |
| `units` | `enforced`, the unit the lead's meter counts and a cap is written in (`image`, `character`, `second` or `token`), and `worst_case`, how the worst case of one request is computed from its parameters before the call: a `formula` with the fields that bound it. `per_image` needs `images_per_request`, `per_character` needs `characters_per_request`, `per_second` needs `seconds_per_request` and `per_million_tokens` needs `input_tokens` (`counted-before-call`) and `max_output_tokens` |
| `price_table` | `currency`, `as_of`, `source`, `estimate_only` (always `true`), `list_prices` (each a named price and an amount as a decimal text) and optional `promotions`, each with its end date |
| `usage_report` | `fields`, the fields of the service's answer that report usage or cost (a path, whether it reports `usage` or `cost`, its unit, whether it may be null or absent), `reports_money` and `source` |
| `limits` | `concurrency`, `rate`, `max_references`, `output_formats`, `max_size`, optionally `result_lifetime_seconds`, and `sources`. A value nobody read is `null`, never a guess |
| `credential` | `credential_ref`, a name and nothing else |
| `provenance` | `c2pa_expected` (whether embedded content credentials are expected in the output), `watermark` (`none`, `invisible-pixel`, `synthid` or `other`), an optional `note` and `sources` |
| `terms` | `commercial_use`, `training_licence` (what the vendor may do with what you send and with what comes back), `opt_out`, `children_content` and `required_disclosure`, each with a summary and its `sources` |
| `rights_decision` | `decision` (`go`, `conditional` or `no-go`), `conditions` and `decided_on` |
| `record_per_item` | what the render records for each item it makes. It always includes `plan_tier`, `terms_accessed` and `model_id`: a book may be published or sold, so each item records the terms it was made under and the plan tier of the account |
| `egress` | `receives`, the parts of a request the service receives (`prompt`, `reference_images`, `style_reference`, `seed`, `size`, `output_format`, `text`, `voice_id`), and `everything_else: stays` |

Every source is an address and the date the page was read, never one without the other, and an address has no user, query or fragment: a source is a page to read, never a place that carries a key.

**The price table is an estimate.** It is a list price read on a date, which the vendor can change. It never says what a call cost, and it never sets a cap: a cap is written in the unit the generator enforces (images, characters, seconds or tokens) in your approved plan, and cents are only an estimate from this table. A promotion is noted with its end date and is never in the estimate. When a service reports no money in its answer (`reports_money` false), the cents stay an estimate after the call as well.

**The worst case.** A formula says how to bound one request from its parameters, so that a render can reserve its worst case before the call. For tokens the input is counted before the call, and `max_output_tokens` is a ceiling the pack declares: the render refuses a request whose parameters could exceed it.

The validator also holds the fields to each other. The enforced unit must be one the modality has, and its formula must be the one that unit goes with; the formula's fields must be present and no other formula's; the price table must hold the lines the formula prices a request with, each once; a `no-go` or a `conditional` decision names its conditions; a decision of `go` does not stand on terms that say commercial use is `no`, and terms that say `no` make the decision `no-go`.

## What a generator can never do

The validator refuses a key anywhere in `generator.json` that looks like one of these, and a value that looks like a secret anywhere:

- **hold a credential**: a key that names an API key, a token of the secret kind, a secret, a password, a vault binding, authorization, a bearer or a cookie (`credential-field`). The one reference is `credential.credential_ref`, a name the trusted side resolves; its value is never in a pack. Prices, costs and token counts are fields a generator has, and are not refused;
- **set a cap**: a key that names a cap, a budget, spending, cents, an allowance, a ceiling or `max_units` (`own-cap`). A cap is a line of your approved plan;
- **accept an output**: a key that names acceptance or approval (`own-acceptance`). Acceptance is your decision, over the hashes of the items.

The refusal of a pack that breaks a rule is `generator-invalid`, with the rule: `schema`, `name`, `layout`, `entry`, `size`, `plain-text`, `credential-field`, `own-cap`, `own-acceptance`, `undeclared-exec`, `units`, `price-table`, `rights-decision` or `record`.

## The verbs

`list`, `show` and `lint` read and change nothing: no file of the library, the state or a project is written. A member and a coordinator may run them; a member's guard refuses any other `generator` verb, and the pack library is protected from a member's writes as it is for skills.

- `qargi generator list`: each generator of the library with its version, modality, enforced unit, rights decision, approval and description; a pack that breaks a rule shows its approval, `invalid` and its count of findings, and none of its fields.
- `qargi generator show NAME`: the service, the credential name, the models and whether each is verified, the enforced unit and its worst case, the price table printed as an estimate as of its date with its source, the usage report, the limits, the provenance, each term with its address and the date it was read, the rights decision with its conditions, what is recorded per item and what the service receives, then the approval. A pack that breaks a rule shows its approval and each finding, none of its fields, and exits 1.
- `qargi generator lint DIR [--name NAME]`: the validator on a pack directory before it is shipped or seeded; `FAIL FILE [RULE] text` per finding, then `generator lint: ok` or `fail`, and the refusal `generator-invalid` for the first finding.

## The shipped generators

qargi ships two generators for the first comparison of illustrations. Both were written on 2026-12-08 from the vendors' pages and terms as they stood on that date; a model is `verified_on: null` because no real call has been made, and the figures are to be read again before a render relies on them.

| Generator | Service | Unit and estimate | Rights decision |
|---|---|---|---|
| `flux-3-1` | FLUX 3.1 Quality of Black Forest Labs, about 1 megapixel, up to 10 reference images, 24 concurrent requests, a prepaid balance that answers 402 at zero | image; an estimate of 0.030 USD an image at list price, with a promotion through 2026-12-17 noted and not used | **conditional**: the licence of each reference must cover its upload and the vendor's perpetual training licence over inputs and outputs, no upload may relate to a real person under 18, the content credentials are kept and a store's disclosure is made |
| `gpt-image-2-6-flare` | GPT-Image-2.6 Flare of OpenAI | token; 5 USD for a million text input tokens, 8 for image input and 30 for image output at list price, the usage of an answer in its `usage` field | **go**: the generated art is disclosed in the book and in shared promotions, references are cleared, and a contract that needs no training of any kind, the safety-classifier use included, is confirmed with the account |

Both carry C2PA content credentials (the first an invisible watermark, the second SynthID). For FLUX the hosts of the regional endpoints and of the result files were not verified and are not listed; for the Flare the output ceiling of the worst case is a figure the pack declares, not one the vendor publishes, and the first real call is to confirm it. The pack says so in its own notes.

Each item a render makes records the terms it was made under, the date they were read and the plan tier of the account, because a book may be published or sold: the same text of a book can need another rights decision when the generator, the plan tier or the store changes.

## What comes later

The render on the lead's side that reads a generator, the credential it names and the cap in your approved plan, with a ledger that reserves the worst case of each call and settles it after; the fake generator the render's tests use; the import, seal and link of a generator; the choice of a generator for each modality in the project's answers; and a medium's `generator_needs` matched against a generator. None of them changes the code chain, and none is in this stage.
