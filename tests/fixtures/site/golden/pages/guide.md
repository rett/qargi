---
title: Keep your first thing
description: "Add a first thing with qargi, list it and look at where things stand, step by step, with the commands checked against the release that this guide names."
doctype: tutorial
---
## 1. Add a thing

Run `qargi thing add first --note hello`, then list with `qargi thing list`.

```bash
qargi thing add first --note hello
qargi thing list --json
qargi status --short
```

## 2. See the state

| Command | Shows |
|---|---|
| `qargi status` | where things stand |
| `qargi help files` | where the things are kept |

Nothing here needs `sudo`.
