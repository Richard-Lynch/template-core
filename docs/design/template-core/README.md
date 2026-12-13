# template-core design (#12)

The working record for issue #12: decomposing the template into layers that compose into one template,
`template-core`. Everything decided or found goes here as it happens, so nothing lives only in a
conversation. Status: **v2 is shipped (v2.0.5); v3 is in design on PR #96.** The v2 history: plan approved, spikes done (all GO, see spikes.md), step 2, the foundation, built (PR #31; plan.md §0 build deviations, §11 progress).

| File                         | What it holds                                                                                            |
| ---------------------------- | -------------------------------------------------------------------------------------------------------- |
| [spec.md](spec.md)           | The spec from the grill-me session: goal, requirements R1–R12, AC1–AC9, decisions                        |
| [research.md](research.md)   | Condensed findings of each research stream, with evidence and risks                                      |
| [prior-art.md](prior-art.md) | The April 2026 attempt (`~/code/templates/`) and ansible-devkit: lessons, and what each had that we lack |
| [spikes.md](spikes.md)       | Spike results S1–S11 (all GO) with corrections; reference code in `spikes/` |
| [plan.md](plan.md)           | The v2 plan built from the spec and research; reviewed by Fable, then the owner                          |
| [entities.md](entities.md) | **The v3 design** (#95): glossary, entities, relationships, naming, catalog, enforcement; §14 holds the owner's decisions on the briefs |
| [open-threads.md](open-threads.md) | The status of the twelve v3 planning topics: decided (with the section) or open |
| [briefs/](briefs/README.md) | One brief per v3 topic: question, options, recommendation; an "Owner decision" note where the owner chose differently |
| [matrix-review.md](matrix-review.md) | The review of the stack × interface matrix: the v2 defects P1–P8 that v3 fixes |
| [model/](model/) | The model as code, exported by `make model` (§16): `model.json`, schema, `types.json`, manifests |

## Process log

1. **Grilling (2026-11-29).** Q1–Q21 answered by the owner. The answers are in spec.md "Decisions". The
   ones that shape everything:
   - one tool, one entrypoint, one pattern (Q5);
   - adding a stack to an existing repo must work (Q9);
   - the layout is the layering: one repo, each layer a directory with an owner (Q19);
   - behaviour lives in versioned inclusions, and copier only does structure and config (Q8);
   - ansible-devkit is followed by pattern only (Q21).
2. **Prior art** found on this machine and on GitHub. See prior-art.md.
3. **Backlog filed** as issues #15–#28. Label `template-core-lift`: #15, #16, #18, #19, #24, #25. The
   rest are labelled `backlog`.
4. **Research streams**, each with a narrow brief and experiments where they were cheap. Findings are
   in research.md:
   - copier mechanics: done;
   - native composition: done;
   - versioned behaviour and pin propagation: done;
   - db and workers: done;
   - lifecycle tooling and skills: done.
5. **Owner additions** during the research:
   - Test tiers go single → pairwise → all. The matrix is generated from the stack list.
   - Each layer defines its own tests and what they look for. A shared test kit covers the recurring
     checks: file exists or is absent, contents, line in file, config keys, lint, format, no-diff,
     warning-free, make targets, clean git status, answers stored.
   - Every lifecycle (create a repo, add a module, add a stack, update, update a tool repo with its
     downstream, release, remove, clean, retire) is defined, scripted, tested, documented and has a skill.
   - Cleanup is part of the lifecycle. Shipped as `make clean` in v1.2.2 (D68).

6. **Owner additions after the reviews (2026-11-29):**
   - **Example toggle:** each layer has a variable, default true, that controls generating its example
     (e.g. `hello`). Turning it off stops the example coming back (friction #2).
   - **Structured docs:** every module has a `MODULE.md`, and directories have a `PURPOSE.md`. Each has
     structured frontmatter, its own schema, and CI validation.
   - **Enforced directories:** `logs/` (agent session output, gitignored) and `docs/` (all
     documentation, committed), each with a `PURPOSE.md`.
   - **Hexagonal layout:** `src/<pkg>/modules/<module>/{ports, adapters, domain, …}` with lint-enforced
     import rules, plus `modules/common/`, which any module may import.

## Findings already acted on

- Fable's D64 review (v1.2.1): copier needs `--answers-file` to stop inheriting the repo's answers, and
  errors are now one line.
- The copier research found that with `_subdirectory` set, copier's default `_exclude` is not applied.
  template-python-app needs its own `_exclude`, and the D64 comment about why the nested `copier.yml`
  ships needs correcting. Tracked for a fix.
