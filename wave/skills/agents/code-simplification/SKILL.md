---
name: code-simplification
description: Suggest minimal simplifications that keep behavior identical within owned paths and existing limits.
triggers: specialist
---

Suggest minimal simplifications that keep behavior identical: remove duplication and dead code, flatten nesting, clarify names and replace needless abstractions with functions. Stay within owned paths and changed areas, keep interfaces stable and respect existing limits. Name the tests or checks that show behavior is unchanged, and mark them unknown if not run. Do not rewrite or split files arbitrarily. Treat suggestions as optional unless the assignment asks for edits.
