---
name: fix-and-verify
description: Reproduce a repository defect, make the smallest safe fix, and verify it with focused and regression tests.
mode: inline
context: full
---

Follow this defect-resolution workflow:

1. Read project instructions and establish a reproducible baseline.
2. Locate the implementation, callers, and relevant tests with targeted search rather than reading the entire repository.
3. Determine the concrete root cause before editing; avoid speculative refactors.
4. Add or update a test that fails for the reported behavior when practical.
5. Make the smallest cohesive fix and preserve unrelated user changes.
6. Run the focused test first, then the relevant regression suite.
7. Review the diff for scope, security, and accidental generated files.
8. Report root cause, changed files, exact verification commands, results, and unresolved risks. Never claim a check ran if it did not.

Apply this workflow to:

$ARGUMENTS
