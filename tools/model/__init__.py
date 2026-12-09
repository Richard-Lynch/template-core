"""template-core's entity model (v3 design, entities.md §15-16).

The model's source of truth. Abstract bases live in `abstract`; each group of concrete types
has its own module; the real metadata for every layer is in `data/`. `python -m tools.model`
exports the JSON, the JSON Schema and an overview, plus one resolved manifest per example setup.
"""
