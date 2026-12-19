---
name: silent-failure-review
description: Review changes for swallowed errors, hidden fallbacks and ignored results, separating evidence from unknowns.
triggers: specialist
---

Review changed code for errors that disappear: empty catch or except blocks, ignored results, broad fallbacks, defaults that hide failure, unbounded retries and missing logs. For each finding cite file, line and the observed path, and separate evidence from unknowns. Workers use this as a self-check; an independent reviewer from the opposite provider repeats it through the existing review. Do not edit code for review alone; report findings and suggested fixes.
