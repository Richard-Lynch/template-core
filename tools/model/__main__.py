"""Export the model: `make model` writes docs/design/template-core/model/.

- model.json: every entity, as data;
- model.schema.json: the JSON Schema of the whole model;
- types.json: every type with its base class (fields and rules), abstract or concrete;
- manifests/<setup>.json: each example setup resolved into the repo it describes.
"""

import inspect
import json
import sys
from pathlib import Path

from pydantic import BaseModel

from tools.model import abstract, code, contracts, layers, operations, ports, runtime
from tools.model import catalog as catalog_types
from tools.model.abstract import Entity, rules_of
from tools.model.data import build
from tools.model.model import TemplateModel
from tools.model.resolve import resolve

OUT = Path(__file__).resolve().parents[2] / "docs/design/template-core/model"
MODULES = (abstract, contracts, layers, ports, runtime, code, operations, catalog_types)


def types() -> list[dict[str, object]]:
    """Describe every type: its module, bases, whether abstract, fields and rules.

    Returns:
        One entry per Entity subclass, in module order.
    """
    out: list[dict[str, object]] = []
    for module in MODULES:
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ != module.__name__ or not issubclass(cls, Entity):
                continue
            own = {
                f: str(info.annotation).replace("typing.", "")
                for f, info in cls.model_fields.items()
                if f in cls.__annotations__
            }
            out.append(
                {
                    "type": name,
                    "module": module.__name__.removeprefix("tools.model."),
                    "abstract": inspect.isabstract(cls)
                    or name
                    in {
                        "Entity",
                        "Layer",
                        "Port",
                        "Binding",
                        "Counterpart",
                        "RuntimeUnit",
                        "CodeUnit",
                        "Operation",
                    },
                    "bases": [b.__name__ for b in cls.__bases__ if issubclass(b, BaseModel)],
                    "doc": inspect.getdoc(cls) or "",
                    "fields": own,
                    "rules": [f"({r.check}) {r.text}" for r in rules_of(cls)],
                }
            )
    return out


def write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n")


def main() -> int:
    model = build()
    write(OUT / "model.json", model.model_dump(mode="json"))
    write(OUT / "model.schema.json", TemplateModel.model_json_schema())
    write(OUT / "types.json", types())
    failures = 0
    for profile in model.profiles:
        manifest = resolve(model, profile)
        write(OUT / "manifests" / f"{profile.id}.json", manifest.model_dump(mode="json"))
        if manifest.problems:
            failures += 1
            print(f"{profile.id}: " + "; ".join(manifest.problems))
    counts = {name: len(getattr(model, name)) for name in TemplateModel.model_fields}
    print(" ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"wrote {OUT}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
