---
title: Read your first table
description: "Read a table with demo, change one row and write it back, step by step, with the calls and the output you should see for each of them as you go along."
doctype: tutorial
---
## 1. Read a table

Call `demo.Parse(path)`, then print the rows.

```bash
go run ./cmd/example table.csv
```

## 2. Write it back

Call `table.Write(path)`. The file is replaced in one step.
