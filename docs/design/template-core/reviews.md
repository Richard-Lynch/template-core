# Reviews of the plan

## Fable review of plan.md (2026-11-29)

**Verdict:** the shape is sound, the lessons from April are the right ones, and the research is well
evidenced. It is not ready for the owner as written: three things won't work, milestone 1 is a big bang,
and the layer declaration duplicates what copier already knows.

**Fact found along the way:** only `app-mr-potato-head` is on the template stream (`_commit: v1.1.4`).
`app-generic-mcp` has no answers file.

**Must fix:**
1. **L3/L4 can't finish inside the devcontainer.** Adding a stack changes `compose.yaml` and the dev
   Dockerfile, and a container can't rebuild itself. Fix with a staleness guard:
   - `dev.py env` writes `CONFIG_HASH` (a hash of `.devcontainer/**` plus `compose.yaml`) into `.env`;
   - compose puts it on the container as a label;
   - `dev.py run` rebuilds, or refuses with "make up", when the label differs.

   The AC3 e2e adds the stack through the host bridge.
2. **AC9 has no plan content.** Add §5b, an Ansible layer:
   `ansible/{stack.mk, .pre-commit-config.yaml, copier.ansible.yml}`, a Dockerfile block, its own
   workflow and ruleset, a CODEOWNERS line, no core edit. Wrinkle: ansible-devkit wants a root
   `devkit.toml`, so the declaration must allow layer-owned root files.
3. **The matrix can't be generated from the declaration as written.** Add `axes` (python: kind,
   interfaces, has_docs) and define pairwise properly, or add an all-but-one tier. Say what happens to
   `features` when `interfaces` arrives.
4. **Simpler layout (verified):** copier renders `_exclude` through Jinja, so
   `_exclude: ["{% if 'db' not in stacks %}db{% endif %}"]` with a plain `template/db/` directory
   behaves identically on copy, add and remove. Use plain directory names and put the declaration
   inside the layer (`template/<layer>/layer.toml`), so a layer is one directory.
5. **Shrink the declaration** to what can't be derived: `name, dir, owner, requires, axes, shared`.
   - owned and seeded come from a render plus the copier config;
   - targets come from `make -pn`;
   - `pins` becomes one generic test: every `@sha256:` or `# renovate:` line has a manager.
6. **Sequencing.**
   - 1a: test kit, by refactoring the existing tests onto it.
   - 1b: Compose devcontainer + `dev.py env` + Compose-aware clean, as a v1 minor (fixes the isolation
     bug).
   - 1c: a v1 cap release: drift says "regenerate", and Renovate is held from copier majors.
   - 1d: the layout move plus tiers, as v2.0.0.
   - 1e: per-stack CI and rulesets, plus workflows-python v3.
   - gitleaks and CODEOWNERS ship independently.
   - db comes before devkit-core: a second real layer proves the contract.
7. **Integration code in another stack:** db's substance lives in `python/…/db/`. Declare it as the
   consuming stack's subdirectory, named after the provider (`shared = ["python/**/db/**", …]`).
8. **Small fixes:**
   - the L9 row's mangled italics;
   - `release-tool` belongs in each tool repo;
   - L1's `uvx copier copy` is the one raw command and needs explicit acceptance;
   - a Renovate bump to an owned file *conflicts* on update rather than being reverted (the one-home
     rule still holds);
   - AC3 should declare `.copier-answers.yml` as a changed file.

**Should consider:**
- **Target naming:** aggregate and lifecycle verbs are unprefixed; stack-internal targets are prefixed.
- **Auto-release:** release automatically only when the diff since the last tag touches nothing but pin
  lines. Defer until steps 1–4 are proven manually.
- **`dk` orchestrates the project venv** (griffe, copier). This affects S5 and the stdlib-only claim.
- **Per-layer docs:** the root README and AGENTS are seeded, so per-layer `<dir>/README.md` and
  `<dir>/AGENTS.md`/`CLAUDE.md` should be owned (Claude loads nested CLAUDE.md files).
- **Fast-tier cost:** pairwise is render + lint_jinja + contract; the full lint runs on single and all.
- **Keep python-library in the e2e.**
- **L6:** a skill plus tests now; the `make layer` scaffold when web arrives.
- **L10:** a checklist, not a parity test.

**Open decisions:** agrees with OD-1 to OD-7.
- OD-1 holds only with the 1c cap release.
- OD-3: `runArgs` is unavailable with Compose; the `.env` project name is read from the CLI's cwd
  (check VS Code and devcontainers/ci).
- OD-5: a validator, not auto-enable.
- OD-7: devkit-core's CI renders template-core's matrix.

**Buried decisions:** whether tool repos are generated from template-core; whether `repo-apply` stays
on the host (`uvx --from git+devkit-core dk repo apply`); accepting L1's raw command.

**Spikes:** keep S1, S2, S3 and S5; S4 is already verified. Add:
- S6: add-stack through the host with the rebuild guard;
- S7: `copier update` of a v1 repo to the v2 layout;
- S8: fast-tier timing;
- in S1, VS Code and the `.env` project name;
- in S3, confirm the Renovate app is on template-core.

## Friction log from app-mr-potato-head (`template-friction.md`, generated on v1.1.4)

Triage. Experiments run while triaging:
- **#17 is already fixed:** quoted `-k` ARGS pass through the v1.2.0 bridge (verified from the host).
- **#2 is REAL and worse than the log feared:** a seeded file the user deleted comes back on the next
  `copier update`, even when the template didn't change it (copier 9.19.1, tested). Every Renovate
  template PR would re-add the hello example.

| # | Item | Verdict | Where |
|---|---|---|---|
| 1 | module-first layout | done in v1.2.0 (modules/<m>/{domain,adapters}) | document it |
| 2 | moved or deleted seeds come back | **must fix**: seeds are copy-once, plus seeds for a newly added stack | plan §4, new spike S9; a v1 fix |
| 3 | entrypoints at fixed paths | document main.py and cli.py as composition roots | docs |
| 4 | flat tests with prefixes | done in v1.2.0 (tests/modules/<m>/) | document it |
| 5 | no project-owned home for rules, docs and skills | **apply**: an explicit ownership map with reserved project paths; template skills namespaced (they would collide with `.claude/skills/<project>`); AGENTS.md is seeded but doesn't say so | plan §4/§7 |
| 6 | layering rules can't be configured | **apply**: import contracts in a project-owned file | plan §5 python |
| 7 | `model_validator` in classmethod-decorators | **bug, fix now** (v1.x) | small PR |
| 8 | the TC-off TYPE_CHECKING pattern | document it | docs |
| 9 | RUF012 on indirect pydantic subclasses | document the `Field(default=…)` pattern | docs |
| 10, 15 | SLF001; filterwarnings caught a real deprecation | no change | — |
| 11 | pydantic generics: keep them static | document it | docs |
| 12 | deptry and transitive imports | no change (being explicit is right) | — |
| 13 | typos and pydantic-core identifiers | apply: pre-seed `_typos.toml` | small PR |
| 14 | os.environ banned in tests | keep the ban; ship hypothesis profiles plus the `--hypothesis-profile` docs | small PR |
| 16 | pyrefly limits with pydantic | document them; keep pyrefly (D8) and track upstream; feeds S2 | docs |
| 17 | quoted ARGS through the bridge | already fixed in v1.2.0; **add a regression test** | test kit |
| 18 | xdist + randomly + registries; exit 2 with no output | apply: make failures visible (pytest summary), plus pattern docs | python layer |
| meta | `[tool.*]` is template-owned, so projects can't tune lint and type config (#6, #7, #9, #12, #14) | **apply**: a project-owned overlay where the tool supports one (ruff `extend`), with the template base owned | plan §5, spike S10 |
