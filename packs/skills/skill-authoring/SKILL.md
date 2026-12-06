---
name: skill-authoring
description: "Draft a skill pack the lead can review: the directory layout, the strict front matter subset, companion files, a description that tells it apart from its neighbours, what a pack never holds, and the lint to pass. Use when a task asks you to write or revise a skill under .qargi-drafts/; not for a tool (MCP server) pack or for project documentation."
---
# Skill authoring

You draft; the lead reviews, imports, links and seals. Work only under `.qargi-drafts/skills/NAME/` in your clone, NAME being the name the task gives. A draft is never merged: return patches.

## Layout

- `SKILL.md` first: front matter, then short imperative instructions. Keep in it only what every use needs.
- A companion is another `.md` file beside it, loaded on demand. Its first line starts `Load when ` and says when to read it; `SKILL.md` routes to it in one line that also says to load it.
- Text files only: no binary, archive, symbolic link, hard link, empty directory, or control or bidirectional character. At most 100 files and 2 MB.
- A link in the body is relative and points inside the pack.
- A script only when the task says the skill carries one: the lead reads it and approves it by name.

## Front matter

The block between the first `---` line and the next, one `key: value` per line.

- `name` equals NAME: lower-case letters and digits in words joined by single hyphens, at most 64 characters, with no word the skills API reserves (the lint names them).
- `description` is one non-blank string of at most 1024 characters with no tag-like text (a `<` followed by a letter or `/`).
- Optional keys: `license`, `compatibility`, `metadata` (one map of strings) and `allowed-tools` (a list of strings). Any other key is a note, not a failure.
- Quote a value that holds `: ` or ` #`, starts with an indicator character such as `-`, `[` or `&`, or reads as another type (true, no, null, a number, a date).
- No tabs, anchors, tags, flow collections or duplicate keys, and no value continued on a further line: use a block scalar (`>` or `|`).

## Description

It is all a model reads to decide whether to load the skill. Say the trigger and the outcome, then what sets this skill apart from its neighbours: the request only it answers, and what it is not for. Read the descriptions of the skills beside it: each request must pick exactly one.

## Never in a pack

- A secret (token, key, password): name where it lives, never its value. The review fails text that looks like one.
- A network command, or an instruction that fetches and runs what it fetched: the review lists each, and the lead must defend it.
- An absolute path, or a user, host or project name: write a placeholder (`DIR`, `NAME`, `PROJECT`) and relative paths.
- An instruction to approve, to skip a check or to write outside the clone.

## Check

Run `qargi skill lint .qargi-drafts/skills/NAME --name NAME` (read only) until its last line is `skill lint: ok`, and quote that line among your gates. A tool draft is checked with `qargi tool lint .qargi-drafts/tools/NAME.tool.json --draft`: it starts with no `vault_ids`, no `write_ok` and every policy `always_ask`; the owner changes that later.
