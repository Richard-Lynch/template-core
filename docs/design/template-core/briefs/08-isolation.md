# 8. Isolation and composite targets

## Questions

How far does the isolation principle (§13) go, and which mechanism enforces it?

## Context

Composite targets are already half-discovered. `template/Makefile` includes `$(sort $(wildcard */stack.mk))`, and every composite runs its `STACK_*` list (`setup: setup-core $(STACK_SETUP)` and so on). The leaks are elsewhere:
- **Services and bindings can't plug in.** db has no make file, so the `db-*` targets live in python's `stack.mk.jinja`.
- **Shared files hold the conditionals.** Jinja `if` and `elif` blocks per file:

  | File | Conditionals |
  | --- | --- |
  | `compose.yaml.jinja` | 9 |
  | `AGENTS.md.jinja` | 10 |
  | `README.md.jinja` | 7 |
  | `REPO.md.jinja` | 6 |
  | `renovate.json5.jinja` | 6 |

  `web/services.yaml` assumes python exists (P1).
- **The docs are partly per-layer already** (`docs/template/<l>.md`), but shared docs describe other layers (P4, P6).

## Options

- **8.1 How composites find targets.**
  - a. **Generalise what exists (recommended).** Every layer, including services and bindings, gets `<l>/layer.mk` (`<s>/<v>.mk` for bindings). Each one appends to per-verb lists: `LAYER_SETUP`, `LAYER_CHECK` and so on, renamed from `STACK_*` in the major release. The Makefile includes `$(wildcard */layer.mk)` plus the bindings that are on. Composites read the same in every repo.
  - b. Pattern rules over every target named `*-check`. Clever but fragile: help output, ordering and project targets would collide.
- **8.2 Compose and environment wiring.**
  - a. **Per-layer `services.yaml`, merged by compose `include` (already the case), and each layer declares what it `exports` (for example `DATABASE_URL`).** The core renders each stack's environment from those exports, so `web/services.yaml` no longer names python.
  - b. Keep the wiring in the root compose with conditionals.
- **8.3 Docs.**
  - a. **Each layer owns `docs/template/<l>.md` and a short README fragment. The README and AGENTS.md include a generated index of the present layers, with one line each and a link.** Shared docs only describe the core. The catalog link is in the index (§13).
  - b. Keep the shared text and fix it case by case.
- **8.4 The enforcement threshold.**
  - a. **Contract tests:** each shared file has a ceiling on its conditionals (initially the post-refactor count, aiming for zero outside the index and the exports). A layer's name may not appear in another layer's files unless it's a declared `consumes` or binding.
  - b. Review only.

## Recommendation

8.1a, 8.2a, 8.3a, 8.4a. This builds on the mechanism already in place rather than adding a new one. Services get `layer.mk` because they now have verbs (topic 5); this reverses §2.3's "no `layer.mk`" rule.

## What it changes

- `stack.mk` becomes `layer.mk` for every layer.
- `STACK_*` becomes `LAYER_*`.
- New fields in the declarations: `exports` and `consumes`.
- README, AGENTS.md and REPO.md become index-driven.
- New contract tests.
- All of this is v3. It is the refactor every later PR builds on, so it comes first in §10.

## Decide

1. Composites: **a** (generalise the lists) or b (pattern rules)?
2. Wiring: **a** (`exports` and `consumes`) or b?
3. Docs: **a** (per-layer docs plus a generated index) or b?
4. Enforcement: **a** (a ceiling on conditionals, and no cross-layer names) or b (review only)?
5. Should services have `layer.mk` (reversing §2.3)? Yes or no.
