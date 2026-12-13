# Codex review of entities.md, round 3 (2026-12-04): what happened to each finding

> Codex has not reviewed entities.md §15–§16 or `tools/model/` (the model as code). That review is Q18 in the decision agenda.

The review ran read-only, over entities.md, matrix-review.md, open-threads.md, DECISIONS.md, README.md and the lifecycles. Each finding had one of three outcomes:
- **fixed**: entities.md was edited;
- **question**: it became an open question in a brief;
- **covered**: an existing brief already answers it.

| #   | Finding                                                                         | Outcome                                                                                         |
| --- | ------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| 1   | One runner per database contradicts unbound databases                           | fixed: §2.5 scopes the rule to managed databases; §3 cardinality is now 0..1                    |
| 2   | Standalone services need targets, but services have no `layer.mk`               | question: briefs/05 (5.1) and briefs/08 (Decide 5)                                              |
| 3   | The static workload always proxies, even for a web-only frontend on a third-party API                              | fixed: §2.6 makes the proxy conditional; design in briefs/04 and briefs/10                         |
| 4   | Every workload is smoked by `python-smoke`, which is wrong for web              | fixed: §2.6 says `<l>-smoke`, with how CLI-only and worker-only apps are smoked                 |
| 5   | Workload selection and image entrypoints are underspecified                     | question: briefs/02 (2.1 `api` derived; 2.5 entrypoints)                                        |
| 6   | Capability provisioning and binding activation aren't separated                 | question: briefs/02 (2.6)                                                                       |
| 7   | "Every layer has a gate" contradicts services having none; one check-name shape | fixed: §2.11 and §3 give gates to stacks and the core; check names declared per gate              |
| 8   | The dev service is called `worker` in one place and `python-worker` in another  | fixed: §2.6 uses `python-worker`                                                                |
| 9   | Profile matching is underspecified                                              | question: briefs/12 (12.1)                                                                      |
| 10  | Catalog statuses: `deferred` isn't in the list; e2e required for a planned profile | fixed: §8.1 adds `deferred`, §2.4 applies the e2e only once supported; rules in briefs/12 (12.2) |
| 11  | No client or `ui` relationship in the model                                     | fixed: §2.7 marks it incomplete; design in briefs/03                                            |
| 12  | Isolation enforcement doesn't define the allowed integration points             | covered: briefs/08 (8.2 `exports` and `consumes`; 8.4 names allowed via binding or consumes)    |
| 13  | How the v2 → v3 upgrade bootstraps is underspecified                            | question: briefs/12 (12.4)                                                                      |
| 14  | How the manifest is generated is underspecified                                 | question: briefs/12 (12.3)                                                                      |
| 15  | D110, D111 and D134 aren't listed as superseded                                 | fixed: §11 rows added                                                                           |
| 16  | D86 and D131 aren't listed as amended                                           | fixed: §11 rows added                                                                           |
| 17  | Wrong citations: D117 and D122 should be D131 and D136                          | fixed: §2.9                                                                                     |
| 18  | Missing questions: entrypoints, upgrade bootstrap, manifest, cross-layer bindings | question: briefs/02, briefs/12; cross-layer bindings covered by briefs/08                     |
| 19  | Missing questions: catalog semantics, unbound capabilities, runner scope        | question: briefs/12 and briefs/02 (2.6); runner scope fixed in §2.5                               |
