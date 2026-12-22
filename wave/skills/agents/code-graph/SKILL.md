---
name: code-graph
description: Trace dependencies and reverse impact within a hash-bound, explicitly selected set of up to 12 files.
triggers: specialist
---

Use the planner's code-graph summary only for the named snapshot. Dependencies are files the target may use. Dependents are files that may rely on it. Check direct consumers and their tests first, then indirect ones. Report missing evidence or changed hashes for replanning. Treat lexical matches as hints, including possible false positives. Absence of a match cannot prove safety. Preserve the assigned scope and budget. Never infer permission to open, modify or dispatch additional files. If the summary is missing, use supplied sources only and report the limitation.
