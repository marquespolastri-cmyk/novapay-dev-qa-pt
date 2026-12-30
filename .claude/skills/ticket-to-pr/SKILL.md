---
name: ticket-to-pr
description: Take a NovaPay ticket from the page it was written on to a reviewed pull request - ticket into specs/, done-when checks, tests first, code, green, review, pull request. Use when someone hands you a ticket or an issue to build.
---

# From ticket to pull request, the Dev & QA way

1. Save the ticket in specs/<name>.md (download it or paste it). Never change the author's text.
2. qa-engineer: add "Done when (our checks)" at the end: one provable line per check, exact amounts in whole cents.
3. Create a branch feat/<short-name>.
4. qa-engineer: write the failing tests first (use the money-test skill for money). Run them: show red.
5. backend-developer: plan the change, wait for the human's OK, change the code until every test passes.
   Never change a test to make it pass.
6. Run python3 -m pytest app/tests: all green. Try it in novapay dev when there is a page to see.
7. Ask the human before novapay deploy. After it, check the change on the live app like a customer.
8. code-reviewer: review against the spec and CLAUDE.md; money rule first. Fix every blocking comment.
9. qa-engineer: tick each Done when line only with its proof.
10. Open a pull request: What changed · Why · How it was tested · the review verdict. The human merges.

## Checks
- Every Done when line ticked with its proof.
- Tests: red before, green after, none weakened.
- No float on money. No secret printed.