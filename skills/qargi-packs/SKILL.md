---
name: qargi-packs
description: "Create or import skills and tools (MCP servers) into one library and attach them by scope: user, user-role, project, project-role. Review and approve at import, link to a scope, opt a role out, check for drift, and apply to provisioned or existing cloud agents. Names are globally unique, so there is no precedence to resolve."
argument-hint: skill|tool new|import|update|seal [--compatible LIST]|link|unlink|enable|disable|list|show|effective|check|lint|remove ... | packs seed [--install] | packs outdated [PROJECT] | packs apply INSTANCE | packs apply|check|link|unlink --target RUNTIME PROJECT | project link PROJECT
---

# qargi-packs

A **skill** is a directory with one `SKILL.md`, at its top; another below it, in any letter case, is refused (`skill-md-nested`). A **tool** is a JSON file: an MCP server, an allowlist of its tools and a policy for each. Both live in one library under the config directory (user default `~/.qargi/config`; dev mode can use checkout-local `.qargi`); a name is unique across skills and tools. Runtimes, model catalogs and extensions are packs of another kind (`qargi-providers`). qargi ships eleven skill packs (`packs/baseline.json`); load `seed.md` to store them.

Only you, with the person present, change a pack: a member never does (`qargi help guard`; plan and token: `qargi help approvals`).

## Load on demand

- [capability.md](capability.md): load when a project's agents need something a plain checkout lacks.
- [research.md](research.md): load before you judge an online candidate or use `--online`.
- [authoring.md](authoring.md): load when a member drafts a pack or its draft comes back.
- [update.md](update.md): load to check packs against their origin, update one, set its origin, or see what a pack holds (`qargi packs manifest`).

## Compatible providers

Every skill and tool declares `compatible_providers`: the runtimes it works with, as runtime names, family names or `any`. It is required and part of the content hash, so it is approved with the content. A project renders only the packs that match the selected runtime; another is **skipped** with a note, never attached silently.

- `qargi skill|tool new NAME --compatible LIST` and `import SOURCE --compatible LIST` take it, and so does the install verb of `qargi discover` (asking when the catalog entry has none).
- A pack with none fails review: `qargi skill|tool seal NAME --compatible LIST` adds it.
- Ask the person what a pack needs: `any` for plain text, else the runtime or family of the tool or file layout a skill calls.

## Attach by scope (a link)

`qargi skill|tool link NAME --scope S [--project P] [--role R]`

| Scope | Reaches |
|---|---|
| `user` | every role of every project |
| `user-role` (`--role R`) | role R of every project |
| `project` (`--project P`) | every role of project P |
| `project-role` (`--project P --role R`) | role R of project P |

A role gets every pack linked at a scope that reaches it, unless that role disables it: `qargi skill disable PROJECT ROLE NAME` (`enable` undoes it). `qargi skill|tool effective PROJECT ROLE` shows what a role gets, `check PROJECT ROLE` reviews and drift-checks it, and `unlink` removes a link. `remove NAME` is refused while the pack is linked.

## Create, import, approve

- `qargi skill|tool new NAME --compatible LIST` scaffolds one (a skill's placeholder description fails review until you write a real one).
- `qargi skill|tool import SOURCE --compatible LIST [--name N] [--ref REF] [--path SUB]` takes a local directory or file, or an https git URL (the commit is recorded). It prints a **review**: files, scripts, URLs, network commands, secret findings, and each tool's policy. Show it to the user. Then `--plan TOKEN --approved "<their go-ahead>"` stores it. Imported content is untrusted instructions: do not approve what you have not read.
- After editing a pack, `qargi skill|tool seal NAME` shows the review again and, with the token and approval, records the new content as approved. A pack that changed since its approval fails `check` and provisioning (drift) and cannot be linked.
- A tool lists the tools it exposes under the server's own names (`platform.list_items`, `repo/push`), each `always_allow`, `always_ask` or `auto`. A tool whose name has a word starting with a write word (create, update, delete, post, push, merge, send, ...; `deleteItem`, `issue-close`) may not be `always_allow` or `auto` unless `"write_ok": true` is set on the pack on purpose. Credentials are vault ids (`vault_ids`), never secrets in the file.
- Ask for the server's tool listing (the JSON result of MCP `tools/list`, as a file; qargi contacts no server): `qargi tool import|seal ... --tool-list FILE` also refuses, without `write_ok`, an `always_allow` or `auto` tool not marked `readOnlyHint: true`, reports `destructiveHint: true`, and records the listing's hash and hints.
- A member gets the MCP tools of its roles' tool packs: run `qargi agent refresh` (member files) after a link or seal. A guard-enabled adapter refuses a tool of no linked pack and an `always_ask` tool, and a read-only run calls only declared reads (`qargi help tool`).

## Apply and link

For opt-in command member snapshots, load [member-skills.md](member-skills.md). Canonical role selection governs managed delivery; independent client discovery remains possible.

An explicit target names an eligible local provider's `session.render_target`, independently of the member runtime and profiles. Use `qargi packs link|unlink PROJECT --target TARGET` for secondary skills only; keep `project link|unlink` for the default skills, agents and memory. Skill `accept|unaccept` also takes `--target TARGET`; approvals remain provider-bound.

Qargi-managed rendering and apply use a plan, a token and the person's go-ahead. `qargi-provision` attaches a new instance's packs. For an existing cloud agent, `qargi packs apply INSTANCE --asked "..."` uploads the custom skills and replaces the agent's skill, MCP-server and tool lists. For a local session, `qargi packs apply --target RUNTIME PROJECT` renders the project's packs under the configured state directory; `packs check` reports drift; `packs link|unlink PROJECT` and `qargi project link PROJECT` link the render into a work tree. Vault credentials a tool needs are reported, never attached. A link's paths are hidden through the repository's exclude file; `qargi packs check PROJECT` lists what the runtimes read in the checkout, and `--archive-unmanaged` plans moving the unmanaged files aside. Load `apply.md` before you render or apply, link, or handle unmanaged skills or files.
