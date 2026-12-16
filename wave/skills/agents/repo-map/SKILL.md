---
name: repo-map
description: Trace direct and transitive dependencies within the approved file set.
triggers: mapping
---

Start from the requested entry point and follow imports, includes and callers in the supplied sources. Treat ranked files as hints. Preserve contracts across dependencies and do not assume omitted code is unused.
