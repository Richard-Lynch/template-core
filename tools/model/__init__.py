"""template-core's entity model (v3 design, entities.md §15-16, model-v3.md).

The only source of truth for what a generated repo has (Q4). Abstract bases live in `abstract`;
each group of concrete types has its own module, in the order a person thinks about a repo
(contracts, layers, kinds, ports, runtime, code, operations, selection); the real metadata is in
`data/`. `answers` maps a selection to and from the answers file; `resolve` turns one into the
manifest. `python -m tools.model` exports the JSON, the JSON Schema, the types, and one resolved
manifest per example setup.
"""
