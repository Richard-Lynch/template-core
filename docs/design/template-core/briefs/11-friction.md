# 11. Adoption friction

> **Owner decision (2026-12-08/09):** The owner overrode 11.1: all of #77, #80, #82, #83, #84 and #86 go into v3 (b), including #83, not just #80 to #82. #83 gets a design note first, then the build, both in v3.0.0 (F6, agenda Q1 = a, 2026-12-13). See [entities.md §14](../entities.md).

## Question

Which open friction issues from the app-generic-mcp adoption (#37) go into v3?

## Context

| Issue | Problem | Where v3 already covers it |
| --- | --- | --- |
| #84 | import-linter fails when `common` has no `ports` | entities.md §2.9 (declared layers) |
| #86 | a domain-only module must carry empty `ports/` and `adapters/` | §2.9 (optional layers) |
| #82 | the owned `Module` has no startup hook or MCP instructions, so `main.py` narrows with `isinstance` | none yet |
| #83 | the web stack's `WebModule` and boundaries don't fit an app shell that composes modules with a shared client | none yet |
| #80 | `make smoke` runs the prod image without a database, so a db app never gets healthy; devkit-core#17 is the open fix | none yet |
| #77 | each layer needs a runbook saying what's automatic and what's a one-time manual step | topic 9, out-of-band steps |
| #81 | an app with its own migrations still carries Alembic | topic 6 |

## Options

- **a. In v3 (recommended): #84, #86, #82, #80, #77 and #81.** #83 gets a design note in v3 and an implementation in v3.x or v4.
  - #84, #86, #77 and #81 fall out of the model work.
  - #80 is a devkit-core release, which the v3 smoke needs.
  - #82 is small, and it's on the owned `Module` that v3 already touches.
  - #83 changes the web module contract, and it needs a real second app shell to design against.
- **b. Everything, including #83.**
- **c. Only what the model work fixes on its own (#84, #86, #77, #81).** The others go to v3.x.

## Recommendation

**a.** #37 adopting onto v3 is the proof that v3 works. It needs #80, #81 and #82, otherwise app-generic-mcp keeps its workarounds.

## What it changes

- The owned `Module` gains `startup()` and `instructions`. That's additive, but it ships in the major.
- A devkit-core release for #80.
- #37 is unblocked.

## Decide

1. **a**, b or c?
2. Should #83 get a design note in v3? Yes or no.
