---
name: type-design-review
description: Review new or changed types for enforced invariants and compatibility of public fields, serialized forms and signatures.
triggers: specialist
---

Review new or changed types for invariants and compatibility. Check that invalid states are hard to build, constructors and validation enforce rules, visibility limits misuse, and public fields, serialized forms and signatures stay compatible. Cite evidence for each finding and mark unknowns. Workers use this as a self-check; an independent reviewer from the opposite provider repeats it through the existing review. Do not edit code for review alone.
