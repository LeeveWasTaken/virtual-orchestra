"""A small JSON Schema validator for the subset our formats use (no third-party dependency).

    errors = validate(doc, schema)          # [] when valid, else ["$.units[0].notes.pitch: expected number", ...]
    validate_file(doc_path, schema_path)

Supported keywords: type (string, number, integer, boolean, object, array, null), const, enum, properties,
required, additionalProperties (bool or schema), items, minItems, maxItems, minimum, maximum, pattern, anyOf,
$ref to "#/$defs/<name>". Long arrays of plain values are checked in one pass. The formats live in docs/formats/.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_TYPES = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "null": lambda v: v is None,
}
_PLAIN = {"string", "number", "integer", "boolean"}


def validate(doc, schema: dict, max_errors: int = 50) -> list[str]:
    errors: list[str] = []
    root = schema

    def resolve(s: dict) -> dict:
        while "$ref" in s:
            ref = s["$ref"]
            if not ref.startswith("#/$defs/"):
                raise ValueError(f"unsupported $ref {ref}")
            s = root["$defs"][ref[len("#/$defs/"):]]
        return s

    def err(path: str, msg: str) -> None:
        if len(errors) < max_errors:
            errors.append(f"{path}: {msg}")

    def check(v, s: dict, path: str) -> None:
        if len(errors) >= max_errors:
            return
        s = resolve(s)
        if "anyOf" in s:
            saved = len(errors)
            for alt in s["anyOf"]:
                check(v, alt, path)
                if len(errors) == saved:
                    return
                del errors[saved:]
            err(path, "matches none of anyOf")
            return
        if "const" in s and v != s["const"]:
            err(path, f"expected {s['const']!r}, got {v!r}")
            return
        if "enum" in s and v not in s["enum"]:
            err(path, f"{v!r} not in {s['enum']}")
            return
        t = s.get("type")
        if t and not _TYPES[t](v):
            err(path, f"expected {t}, got {type(v).__name__}")
            return
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if "minimum" in s and v < s["minimum"]:
                err(path, f"{v} < minimum {s['minimum']}")
            if "maximum" in s and v > s["maximum"]:
                err(path, f"{v} > maximum {s['maximum']}")
        if isinstance(v, str) and "pattern" in s and not re.search(s["pattern"], v):
            err(path, f"{v!r} does not match {s['pattern']}")
        if isinstance(v, dict):
            props = s.get("properties", {})
            for k in s.get("required", []):
                if k not in v:
                    err(path, f"missing required '{k}'")
            extra = s.get("additionalProperties", True)
            for k, val in v.items():
                if k in props:
                    check(val, props[k], f"{path}.{k}")
                elif extra is False:
                    err(path, f"unexpected property '{k}'")
                elif isinstance(extra, dict):
                    check(val, extra, f"{path}.{k}")
        if isinstance(v, list):
            if "minItems" in s and len(v) < s["minItems"]:
                err(path, f"{len(v)} items < minItems {s['minItems']}")
            if "maxItems" in s and len(v) > s["maxItems"]:
                err(path, f"{len(v)} items > maxItems {s['maxItems']}")
            items = s.get("items")
            if items is not None:
                it = resolve(items)
                plain = set(it) <= {"type", "description"} and it.get("type") in _PLAIN
                if plain:                       # fast path for long columns of plain values
                    ok = _TYPES[it["type"]]
                    for i, x in enumerate(v):
                        if not ok(x):
                            err(f"{path}[{i}]", f"expected {it['type']}, got {type(x).__name__}")
                            break
                else:
                    for i, x in enumerate(v):
                        check(x, items, f"{path}[{i}]")

    check(doc, schema, "$")
    return errors


def load_schema(name: str) -> dict:
    """A format from docs/formats/ by file stem, e.g. load_schema('piece-v2')."""
    root = Path(__file__).resolve().parents[2] / "docs" / "formats"
    return json.loads((root / f"{name}.schema.json").read_text(encoding="utf-8"))


def validate_file(doc_path, schema_name: str) -> list[str]:
    return validate(json.loads(Path(doc_path).read_text(encoding="utf-8")), load_schema(schema_name))
