---
name: test-coverage-review
description: Review whether tests cover changed behavior, error branches and boundary cases, citing evidence and marking unknowns.
triggers: specialist
---

Review whether tests cover changed behavior, not just lines. List untested paths, error branches and boundary cases such as empty, maximum, invalid and concurrent input. Cite the code and the missing or existing test as evidence, and mark anything not run as unknown. Workers use this as a self-check; an independent reviewer from the opposite provider repeats it through the existing review. Do not edit code or add tests for review alone; report gaps by priority.
