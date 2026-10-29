"""Export JSON Schemas for the FIDP data models.

Two files are written:

* ``build/contracts.schema.json``  - wire contracts only (``fidp_contracts``). This is the input to
  json-schema-to-typescript and produces ``apps/web/src/lib/contracts.d.ts``.
* ``build/all-models.schema.json`` - everything: wire contracts + ``fidp_core`` / ``fidp_eval`` /
  ``fidp_api`` models + the SQLAlchemy tables. For documentation and tooling, not for the frontend.

Why the old export missed models
--------------------------------
* ``models_json_schema()`` only sees what it is handed, so models must be *discovered*. This script
  walks every submodule of each package instead of relying on hand-maintained import lists.
* Database tables are SQLAlchemy ORM classes, not Pydantic models. They have no JSON Schema, so they
  are described here by reflecting ``Base.metadata`` (columns, nullability, keys, indexes).
* ``fidp_core`` models are stdlib dataclasses, and ``models_json_schema()`` only takes Pydantic
  classes, so dataclasses, enums and union aliases (``AnyResult``, ``PipelineEvent``,
  ``JobPayload``,
  ``DocumentTypeChoice``) go through ``TypeAdapter`` and are merged into the same ``$defs``.
* Generic models (``Paged[T]``) are only schematizable once parametrized; see ``GENERIC_INSTANCES``.

Usage (from the repo root)::

    uv run python scripts/export_json_schema.py                       # write both files
    uv run python scripts/export_json_schema.py build/contracts.schema.json  # legacy positional arg
    uv run python scripts/export_json_schema.py --check               # CI: fail if files are stale
    uv run python scripts/export_json_schema.py --mode serialization  # TS types of what API emits

Then generate the TypeScript (``--unreachableDefinitions`` is required: the root schema has no
properties, so every ``$def`` is "unreachable" and would otherwise be dropped)::

npx json-schema-to-typescript -i build/contracts.schema.json \
-o apps/web/src/lib/contracts.d.ts --unreachableDefinitions
"""

from __future__ import annotations

import argparse
import dataclasses
import enum
import importlib
import inspect
import json
import pkgutil
import sys
import types
import typing
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel, TypeAdapter
from pydantic.json_schema import models_json_schema
from pydantic_settings import BaseSettings

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WIRE_OUT = ROOT / "build" / "contracts.schema.json"
DEFAULT_ALL_OUT = ROOT / "build" / "all-models.schema.json"

Mode = Literal["validation", "serialization"]

# --------------------------------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------------------------------

WIRE_PACKAGES = ["fidp_contracts"]
# Packages added for the "all models" schema. Missing optional packages are skipped with a warning.
EXTRA_PACKAGES = ["fidp_core", "fidp_eval", "fidp_api"]
DB_MODULE = "fidp_api.db"  # exposes `Base` (SQLAlchemy DeclarativeBase) once models are imported

# Submodules that are not model definitions (importing them is pointless or has side effects).
SKIP_MODULE_SUFFIXES = (".testing", ".__main__", ".tests")
# Classes that are bases/mixins, not models. They would emit empty interfaces.
SKIP_CLASS_NAMES = {"Contract"}


def generic_instances() -> list[tuple[str, Any]]:
    """Concrete instantiations of generic wire models. Add one line per paged endpoint.

    A generic like ``Paged[T]`` cannot be turned into a schema until ``T`` is bound, so each entry
    below becomes its own ``$def`` (Pydantic names it ``Paged_DocumentRecord_``; the TS name
    is ``PagedDocumentRecord``).
    """
    from fidp_contracts.audit import AuditEvent
    from fidp_contracts.common import Paged
    from fidp_contracts.doctypes.registry import EXTRACTION_MODELS
    from fidp_contracts.documents import DocumentRecord
    from fidp_contracts.llm import LlmExtractionEnvelope
    from fidp_contracts.views import ResultVersionSummary, RunSummary

    instances: list[tuple[str, Any]] = [
        ("Paged_DocumentRecord_", Paged[DocumentRecord]),
        ("Paged_ResultVersionSummary_", Paged[ResultVersionSummary]),
        ("Paged_RunSummary_", Paged[RunSummary]),
        ("Paged_AuditEvent_", Paged[AuditEvent]),
    ]

    # Dynamically register LlmExtractionEnvelope for every registered document type plugin.
    # Alias to Any so mypy permits dynamic runtime parameterization over model_cls.
    envelope_factory: Any = LlmExtractionEnvelope
    for model_cls in EXTRACTION_MODELS.values():
        instances.append(
            (
                f"LlmExtractionEnvelope_{model_cls.__name__}_",
                envelope_factory[model_cls],
            )
        )

    return instances


# --------------------------------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------------------------------


class Discovered:
    """Everything found in a set of packages."""

    def __init__(self) -> None:
        self.models: dict[type, str] = {}  # pydantic BaseModel subclasses -> module
        self.dataclasses: dict[type, str] = {}
        self.enums: dict[type, str] = {}
        self.aliases: dict[str, Any] = {}  # public name -> typing alias (unions of models/literals)
        self.skipped: list[str] = []  # human-readable "what / why"

    def merge(self, other: Discovered) -> None:
        self.models.update(other.models)
        self.dataclasses.update(other.dataclasses)
        self.enums.update(other.enums)
        for k, v in other.aliases.items():
            self.aliases.setdefault(k, v)
        self.skipped += other.skipped


def import_submodules(package: str) -> list[types.ModuleType]:
    """Import ``package`` and every submodule. Import errors are loud: a broken module must not
    silently vanish from the schema."""
    root = importlib.import_module(package)
    mods = [root]
    for info in pkgutil.walk_packages(root.__path__, prefix=f"{package}."):
        if info.name.endswith(SKIP_MODULE_SUFFIXES) or ".tests." in info.name:
            continue
        mods.append(importlib.import_module(info.name))
    return mods


def _is_unbound_generic(cls: type[BaseModel]) -> bool:
    return bool(cls.__pydantic_generic_metadata__["parameters"])


def _is_model_union(tp: Any) -> bool:
    """True for unions made only of models / enums / string literals, e.g.
    ``Annotated[A | B, Field(discriminator=...)]`` or ``DocumentType | Literal["auto"]``."""
    while get_origin(tp) is typing.Annotated:
        tp = get_args(tp)[0]
    if get_origin(tp) not in (typing.Union, types.UnionType):
        return False
    members = get_args(tp)

    def ok(m: Any) -> bool:
        if get_origin(m) is Literal:
            return True
        return inspect.isclass(m) and (issubclass(m, BaseModel) or issubclass(m, enum.Enum))

    return len(members) > 1 and all(ok(m) for m in members)


def discover(package: str) -> Discovered:
    found = Discovered()
    for mod in import_submodules(package):
        for name, obj in vars(mod).items():
            if name.startswith("_"):
                continue
            # Type aliases: only record those defined in this package's namespace.
            if not inspect.isclass(obj) and _is_model_union(obj):
                found.aliases.setdefault(name, obj)
                continue
            if not inspect.isclass(obj) or obj.__module__ != mod.__name__:
                continue  # re-export / imported from elsewhere: counted where it is defined
            if obj.__name__ in SKIP_CLASS_NAMES:
                continue
            if issubclass(obj, BaseSettings):
                found.skipped.append(f"{obj.__module__}.{obj.__name__}: BaseSettings (env config)")
            elif issubclass(obj, BaseModel):
                if _is_unbound_generic(obj):
                    found.skipped.append(
                        f"{obj.__module__}.{obj.__name__}: unbound generic (see generic_instances)"
                    )
                else:
                    found.models[obj] = mod.__name__
            elif dataclasses.is_dataclass(obj):
                found.dataclasses[obj] = mod.__name__
            elif issubclass(obj, enum.Enum):
                found.enums[obj] = mod.__name__
    return found


# --------------------------------------------------------------------------------------------------
# Schema building
# --------------------------------------------------------------------------------------------------


def _defs_of(schema: dict[str, Any]) -> dict[str, Any]:
    return schema.pop("$defs", {})


def _merge_def(defs: dict[str, Any], name: str, schema: dict[str, Any], origin: str) -> None:
    """Add ``name`` to ``defs``; the same name must never map to two different schemas."""
    if name in defs and defs[name] != schema:
        raise SystemExit(
            f"error: conflicting definitions for {name!r} (second source: {origin}).\n"
            "Two different types share one name; rename one of them."
        )
    defs[name] = schema


def adapter_schema(tp: Any, mode: Mode) -> dict[str, Any]:
    return TypeAdapter(tp).json_schema(mode=mode, ref_template="#/$defs/{model}")


def add_via_adapter(defs: dict[str, Any], name: str, tp: Any, mode: Mode) -> None:
    """Dataclasses, enums, unions and bound generics: build with TypeAdapter and merge the result
    (and any nested ``$defs``) into the shared definitions."""
    schema = adapter_schema(tp, mode)
    for dname, dschema in _defs_of(schema).items():
        _merge_def(defs, dname, dschema, name)
    if schema == {"$ref": f"#/$defs/{name}"}:
        return  # recursive model: its own def was already merged above
    _merge_def(defs, name, schema, name)


def _drop_property_titles(node: Any) -> Any:
    """Remove Pydantic's auto-generated ``title`` from property schemas.

    json-schema-to-typescript turns every titled property into an exported alias
    (``export type Code = string``, ``Message``, ``Details``...), which floods contracts.d.ts and
    causes ``Currency1``-style name clashes. Titles on ``$defs`` entries are kept: they name the
    interfaces. A *field* called ``title`` is untouched: only the schema values are inspected.
    """
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                out[key] = {
                    pname: _drop_property_titles(
                        {k: v for k, v in psch.items() if k != "title"}
                        if isinstance(psch, dict)
                        else psch
                    )
                    for pname, psch in value.items()
                }
            else:
                out[key] = _drop_property_titles(value)
        return out
    if isinstance(node, list):
        return [_drop_property_titles(v) for v in node]
    return node


def _tuples_to_draft7(node: Any) -> Any:
    """Pydantic emits tuples as 2020-12 ``prefixItems``; json-schema-to-typescript only understands
    the draft-07 form (``items: [..]``) and otherwise types every slot ``unknown`` (so ``Rect``
    would become ``[unknown, unknown, unknown, unknown]``)."""
    if isinstance(node, dict):
        out = {k: _tuples_to_draft7(v) for k, v in node.items()}
        if "prefixItems" in out:
            out["items"] = out.pop("prefixItems")
            out["additionalItems"] = False
        return out
    if isinstance(node, list):
        return [_tuples_to_draft7(v) for v in node]
    return node


def build_schema(
    found: Discovered,
    *,
    mode: Mode,
    title: str,
    description: str,
    with_generics: bool,
    with_tables: bool,
    keep_titles: bool,
) -> tuple[dict[str, Any], list[str]]:
    """Returns (schema, warnings)."""
    warnings: list[str] = []

    # Drop anything Pydantic cannot schematize *individually*, so one bad model is reported by name
    # rather than aborting the whole export.
    models: list[type[BaseModel]] = []
    for cls in sorted(found.models, key=lambda c: (found.models[c], c.__name__)):
        try:
            adapter_schema(cls, mode)
            models.append(cls)
        except Exception as exc:
            warnings.append(f"skipped model {cls.__module__}.{cls.__name__}: {exc}")

    # Same-named classes in different modules would get module-qualified names. That is legal, but
    # it makes TS names unstable, so say so.
    by_name: dict[str, list[str]] = defaultdict(list)
    for cls in [*models, *found.dataclasses, *found.enums]:
        by_name[cls.__name__].append(f"{cls.__module__}.{cls.__qualname__}")
    for n, where in by_name.items():
        if len(where) > 1:
            warnings.append(f"name collision {n!r}: {', '.join(sorted(where))}")

    # 1) Pydantic models: the requested models_json_schema() path.
    _, top = models_json_schema(
        [(m, mode) for m in models],
        title=title,
        description=description,
        ref_template="#/$defs/{model}",
    )
    defs: dict[str, Any] = _defs_of(top)

    # 2) Everything models_json_schema() cannot take.
    for dc in sorted(found.dataclasses, key=lambda c: c.__name__):
        try:
            add_via_adapter(defs, dc.__name__, dc, mode)
        except Exception as exc:
            warnings.append(f"skipped dataclass {dc.__module__}.{dc.__name__}: {exc}")
    for en in sorted(found.enums, key=lambda c: c.__name__):
        add_via_adapter(defs, en.__name__, en, mode)  # standalone enums nobody references
    for alias_name, alias in sorted(found.aliases.items()):
        add_via_adapter(defs, alias_name, alias, mode)
    if with_generics:
        for gname, gtype in generic_instances():
            add_via_adapter(defs, gname, gtype, mode)
    if with_tables:
        tables, table_warnings = sqlalchemy_tables()
        warnings += table_warnings
        for tname, tschema in tables.items():
            _merge_def(defs, tname, tschema, "sqlalchemy")

    defs = _tuples_to_draft7(defs)
    if not keep_titles:
        defs = _drop_property_titles(defs)

    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": title,
        "description": description,
        "type": "object",
        "properties": {},
        "additionalProperties": False,
        "$defs": {k: defs[k] for k in sorted(defs)},
    }
    return schema, warnings


# --------------------------------------------------------------------------------------------------
# SQLAlchemy tables -> JSON-Schema-shaped descriptions
# --------------------------------------------------------------------------------------------------


def _column_schema(col: Any) -> dict[str, Any]:
    """JSON Schema fragment for one column. JSON/JSONB columns hold contract models, so they are
    left open here; the contract that lives in them is documented via ``x-contract``."""
    from sqlalchemy import (
        JSON,
        Boolean,
        DateTime,
        Float,
        Integer,
        Numeric,
        String,
        Text,
    )
    from sqlalchemy.types import TypeDecorator

    t = col.type
    impl = t.impl_instance if isinstance(t, TypeDecorator) else t
    # `JSON().with_variant(JSONB, "postgresql")` is a Variant wrapper around the base type.
    base = getattr(impl, "impl", impl)
    base = base() if inspect.isclass(base) else base

    if isinstance(base, JSON) or type(base).__name__ == "JSONB":
        sch: dict[str, Any] = {}
        sch["x-sql-type"] = "JSONB"
    elif isinstance(base, Boolean):
        sch = {"type": "boolean"}
    elif isinstance(base, Integer):  # BigInteger subclasses Integer
        sch = {"type": "integer"}
    elif isinstance(base, Float | Numeric):
        sch = {"type": "number"}
    elif isinstance(base, DateTime):
        sch = {"type": "string", "format": "date-time"}
    elif isinstance(base, String | Text):  # Text subclasses String
        sch = {"type": "string"}
        if getattr(base, "length", None):
            sch["maxLength"] = base.length
    else:
        sch = {"x-sql-type": type(base).__name__}

    if col.nullable and "type" in sch:
        sch = {
            "anyOf": [
                {k: v for k, v in sch.items() if not k.startswith("x-")},
                {"type": "null"},
            ]
        } | {k: v for k, v in sch.items() if k.startswith("x-")}
    return sch


def sqlalchemy_tables() -> tuple[dict[str, dict[str, Any]], list[str]]:
    """One definition per ORM class, named after the class (``DocumentRow``), carrying ``x-table``
    metadata. These are not wire types and are never part of contracts.schema.json."""
    warnings: list[str] = []
    try:
        db = importlib.import_module(DB_MODULE)
    except ModuleNotFoundError as exc:
        return {}, [f"tables skipped: cannot import {DB_MODULE} ({exc})"]
    importlib.import_module(f"{DB_MODULE}.models")  # make sure every table is registered
    base = db.Base

    out: dict[str, dict[str, Any]] = {}
    for mapper in sorted(base.registry.mappers, key=lambda m: m.class_.__name__):
        cls, table = mapper.class_, mapper.local_table
        props = {c.name: _column_schema(c) for c in table.columns}
        fks = {
            c.name: f"{fk.column.table.name}.{fk.column.name}"
            for c in table.columns
            for fk in c.foreign_keys
        }
        out[cls.__name__] = {
            "title": cls.__name__,
            "description": (inspect.getdoc(cls) or f"Table `{table.name}`").splitlines()[0],
            "type": "object",
            "properties": props,
            "required": [c.name for c in table.columns if not c.nullable],
            "additionalProperties": False,
            "x-table": table.name,
            "x-primary-key": [c.name for c in table.primary_key.columns],
            "x-foreign-keys": fks,
            "x-indexes": sorted(
                (
                    {
                        "name": i.name,
                        "columns": [c.name for c in i.columns],
                        "unique": bool(i.unique),
                    }
                    for i in table.indexes
                ),
                key=lambda i: str(i["name"]),
            ),
        }
    if not out:
        warnings.append("no SQLAlchemy tables found on Base.registry")
    return out, warnings


# --------------------------------------------------------------------------------------------------
# I/O
# --------------------------------------------------------------------------------------------------


def render(schema: dict[str, Any]) -> str:
    # Property order is preserved (it is the TS field order); only $defs is sorted.
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def write_or_check(path: Path, text: str, check: bool) -> bool:
    """Returns True if the file is (now) up to date."""
    current = path.read_text(encoding="utf-8") if path.exists() else None
    if check:
        return current == text
    path.parent.mkdir(parents=True, exist_ok=True)
    if current != text:
        path.write_text(text, encoding="utf-8")
    return True


def load_packages(names: list[str], *, optional: bool) -> Discovered:
    found = Discovered()
    for name in names:
        try:
            found.merge(discover(name))
        except ModuleNotFoundError as exc:
            if not optional or exc.name != name:
                raise
            found.skipped.append(f"package {name}: not installed (skipped)")
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument(
        "wire_out",
        nargs="?",
        type=Path,
        default=DEFAULT_WIRE_OUT,
        help=f"wire contracts schema (default: {DEFAULT_WIRE_OUT.relative_to(ROOT)})",
    )
    ap.add_argument(
        "--all-out",
        type=Path,
        default=DEFAULT_ALL_OUT,
        help=f"all-models schema (default: {DEFAULT_ALL_OUT.relative_to(ROOT)})",
    )
    ap.add_argument("--skip-all", action="store_true", help="only write the wire schema")
    ap.add_argument(
        "--mode",
        choices=["validation", "serialization"],
        default="validation",
        help="validation: fields with defaults are optional, Decimal is number|string.\n"
        "serialization: fields with defaults are required, Decimal is string.",
    )
    ap.add_argument(
        "--keep-titles",
        action="store_true",
        help="keep per-property titles (produces many alias types in contracts.d.ts)",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="write nothing; exit 1 if an output file differs from what would be written",
    )
    args = ap.parse_args(argv)

    mode: Mode = args.mode
    ok = True

    # ---- wire contracts -------------------------------------------------------------------------
    wire = load_packages(WIRE_PACKAGES, optional=False)
    wire_schema, wire_warn = build_schema(
        wire,
        mode=mode,
        title="FIDPContracts",
        description="FIDP wire contracts (generated from Pydantic; do not edit).",
        with_generics=True,
        with_tables=False,
        keep_titles=args.keep_titles,
    )
    ok &= write_or_check(args.wire_out, render(wire_schema), args.check)
    print(
        f"wire : {len(wire_schema['$defs']):>4} definitions -> {_rel(args.wire_out)}"
        + ("" if not args.check else ("  (up to date)" if ok else "  (STALE)"))
    )

    # ---- all models -----------------------------------------------------------------------------
    all_warn: list[str] = []
    all_found = wire
    if not args.skip_all:
        all_found = Discovered()
        all_found.merge(wire)
        all_found.merge(load_packages(EXTRA_PACKAGES, optional=True))
        all_schema, all_warn = build_schema(
            all_found,
            mode=mode,
            title="FIDPAllModels",
            description="Every FIDP model: wire contracts, core dataclasses, API models, tables.",
            with_generics=True,
            with_tables=True,
            keep_titles=True,  # documentation file: keep titles
        )
        all_ok = write_or_check(args.all_out, render(all_schema), args.check)
        ok &= all_ok
        n_tables = sum(1 for d in all_schema["$defs"].values() if "x-table" in d)
        print(
            f"all  : {len(all_schema['$defs']):>4} definitions ({n_tables} tables) -> "
            f"{_rel(args.all_out)}"
            + ("" if not args.check else ("  (up to date)" if all_ok else "  (STALE)"))
        )
        # the wire schema must be a strict subset of the full one
        leaked = set(wire_schema["$defs"]) - set(all_schema["$defs"])
        if leaked:
            print(f"error: wire definitions missing from all-models schema: {sorted(leaked)}")
            ok = False

    for w in dict.fromkeys(wire_warn + all_warn):
        print(f"warning: {w}", file=sys.stderr)
    for s in dict.fromkeys(all_found.skipped):
        print(f"note: skipped {s}", file=sys.stderr)

    if args.check and not ok:
        print(
            "schema files are stale: run `uv run python scripts/export_json_schema.py`",
            file=sys.stderr,
        )
    return 0 if ok else 1


def _rel(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


if __name__ == "__main__":
    raise SystemExit(main())
