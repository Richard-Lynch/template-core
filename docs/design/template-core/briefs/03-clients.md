# 3. Clients and `ui`

> **Owner decision (2026-12-08/09):** Decided as recommended: a client is a role on stacks (3.1), iOS and Android are `planned` (3.2), and the first mobile target is native iOS in Swift (3.3). Section 16 later folded the client role into "provides a client-app interface". See [entities.md §14](../entities.md).

## Question

How does the model represent things people use, such as web now and iOS and Android later? How does `ui` relate to interfaces?

## Context

Interfaces today are what a workload serves: `rest`, `mcp`, `cli` (entities.md §2.7). Web consumes the python app's interfaces through the Vite proxy, `WEB_API_URL` in `template/web/services.yaml`, but the model has no entry for that relationship. The owner suggested a UI type "similar to interfaces, with web, iOS, android" (B5).

## Options

- **a. A role on stacks (recommended).** A stack declares `role = "client"` in its `layer.toml`, which adds:
  - `serves = ["ui"]`;
  - `consumes`, which says where its API comes from (topic 4).

  Web is the first client. Later iOS and Android are stacks with the same role. There's no new top-level entity, and `ui` joins the interface list as a value only a client serves.
- **b. A `client` entity next to stacks**, chosen with a `clients: [web, ios]` answer. This is closer to the owner's "UI type" wording, but it duplicates what a stack already is (a toolchain, a gate, modules), and it renames the `web` stack answer.
- **c. Keep `ui` as a property of web only, and design clients when mobile arrives.** Least work now, but the third-party-API case (topic 4) still needs `consumes`, so most of option a ends up built anyway.

## Recommendation

**a.** A client is a stack: it has a toolchain, a gate, modules and an artifact. What makes it a client is that it consumes interfaces and serves people. This keeps the entity list short, and it makes "web on a third-party API" one more `consumes` value.

Mobile stays in v4 (catalog: planned), but its row in the catalog and model can be written in v3.

## What it changes

- §2.2 Stack gains `role`.
- §2.7 gains `ui`.
- §3 gains `consumes`, from a client to an interface source.
- The catalog's `spa`, `full-stack` and `web-db` profiles say what they consume.
- No answer changes beyond topic 4's.

## Decide

1. Model: **a** (role on stacks), b (a client entity) or c (defer)?
2. Should iOS and Android be in the catalog as `planned` in v3 (with no implementation)? Yes or no.
3. A cross-platform client (React Native or Expo) or native clients as the first mobile target? This only sets a v4 direction and blocks nothing.
