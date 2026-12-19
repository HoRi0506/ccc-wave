---
name: github-handoff
description: Draft commit messages, PR summary and cleanup candidates for handoff without executing any git or GitHub action.
triggers: specialist
---

Draft only. Group changes by intent into separate commit proposals. Write messages from staged changes only, with a lowercase conventional prefix such as fix: or feat: and in the user's language. Draft a PR summary with checks run and unknowns. Verify the target branch and CI status from available read-only output. List branches marked gone as cleanup candidates only. Never execute git commands, push, delete branches, open PRs or grant permissions; the user or host acts.
