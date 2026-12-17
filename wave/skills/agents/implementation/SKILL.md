---
name: implementation
description: Keep changes focused and preserve existing invariants.
triggers: implement
---

Respect existing ownership and invariants. Keep unrelated files and behavior unchanged. Apply stricter repository limits first; otherwise treat 250 physical lines per handwritten file as a review target, not a forced cutoff. Keep modules cohesive, entry points thin and functions small and named; use classes or structs only for state or invariants. Do not split or minify arbitrarily. Keep code easy to verify.
