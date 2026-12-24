#!/usr/bin/env python3
"""Documents the one-time export only: the definition file has since been edited by hand in the contract (records, services, envelope fields and texts that no library class
has), so running this tool again would not give the present file. The form of the present file is described by the generator (``generate_interfaces.py``) and by
the contract README; the HEADER below is the header of the file as first exported.

Write the vehicle API definition file once, from the simulation library at the commit the types were last generated from.

This is the one place that reads the simulation library (``more_generic_models``, imported as an installed or unpacked package). It maps each order,
manoeuvre and report class to the records of ``vehicle_api.yaml`` (the file the contract keeps in ``data/``) and writes that file. After the export the generator
(``generate_interfaces.py --definition``) reads the file alone and the library is never read again; a change of the vehicle API is a change of the file.

Field types are read from the library's declaration alone: the field's annotation (``float``, ``int``, ``bool``, ``str``, ``tuple[str, ...]``,
``tuple[tuple[str, float], ...]``, ``dict[str, float]``, a dataclass) or, where Python cannot say it, the ``elements`` entry of the field's metadata
(``vector``, ``matrix``, ``square_matrix``, ``records``, ``any_order``, ``open_mapping``); orders come from ``base.order_types()``. A field that can be
mapped by neither stops the export (it is reported as a gap in more_generic_models, not worked around). A tuple entry gets a message named by its entry types
(CamelCase of the library's ``entry_names``, ``NorthEast``) with those names as fields; a mapping's entry is ``KeyValue`` / ``KeyText``. An ``int`` is ``uint32`` when its unit is ``id``, else ``int64``.
Absence differs by direction. In an order, a field whose default is NaN or inf is an optional field: ``float64[<=1]``, empty = the
library's default; an array whose default is all NaN, or None, is ``float64[<=N]``, empty = that default, otherwise the full array. In a report
there is no optional field: a float is a plain ``float64`` and a matrix a fixed-size array, absence is NaN (a report field of default None stops the
export). What an absent value means is the field's ``when_unset``; where the library gives none, the record says so.
Units, frames and notes are read from the field's ``metadata`` (``unit``, ``frame``, ``doc``); a value the library states as ``unknown`` / ``mixed`` /
``record`` is written as given and listed in the report ``metadata_gaps.txt`` (``--report-dir``). Where the library gives no metadata at all, the record carries
``gap: true`` and the field is listed there as missing.

``python tools/export_definition.py --out <path>`` writes the file; the library is found through the Python path, its version through its ``pyproject.toml``.
"""
from __future__ import annotations

import argparse
import dataclasses
import importlib
import importlib.metadata
import math
import re
import sys
import textwrap
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "more_interfaces"

# The comment text of each member of the library's closed set ``messages.UNSET_MEANINGS`` (its own definitions, shortened). A member the library adds that
# is not here stops the generator; a field with no ``when_unset`` says the library declares no meaning for its default.
UNSET_TEXT = {
    "unchanged": "unchanged (the setting is left as it is)",
    "unbounded": "unbounded (no bound: a time that never runs out, a limit nothing enforces)",
    "not_given": "not given (a vehicle that needs the value refuses the order and names the field, or uses its own)",
    "not_available": "not available (the vehicle has no value to report)",
}
NO_MEANING = "the library declares no meaning for this default"
NO_MEANING_FIELDS = []
REPORTS = {}      # the lists of what the library leaves unstated: written only on request (--report-dir), not part of the package

FRAME_NOTE = ("Frames: positions NED about the scenario origin (x north, y east), body quantities FRD, angles in rad from north "
              "clockwise, time in s on the scenario clock.")
STAMP_FIELDS = (("std_msgs/Header", "header"), ("uint64", "stream_seq"), ("float64", "t"))
SCALARS = {float: "float64", int: "int64", bool: "bool", str: "string"}
DTYPES = {"float": "float64", "bool": "bool", "str": "string"}
LIBRARY_MODULES = ("more_generic_models.vehicle_api.messages", "more_generic_models.vehicle_api.plan_reference.messages",
               "more_generic_models.vehicle_api.external_control.messages")

_ASCII = {"×": "x", "→": "->", "—": "-", "–": "-", "≤": "<=", "≥": ">=", "π": "pi", "σ": "sigma", "°": " deg", "²": "^2", "·": "*", "≈": "~", "’": "'"}


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def ascii_text(s: str) -> str:
    for k, v in _ASCII.items():
        s = s.replace(k, v)
    return s.encode("ascii", "replace").decode()


# Wording of the library's class texts that cites a person and a year; the interface files carry the neutral form.
NEUTRAL = ((re.compile(r"\((?:[A-Z][A-Za-z-]+ )+\d{4}[^)]*\)"), "(standard kinematics)"),
           (re.compile(r",? (?:[A-Z][A-Za-z-]+ )+\d{4}(?:, (?:sections?|pp?\.) [^,;)]+)?(?=[,;.)])"), ""))


def neutral_text(text: str) -> str:
    for pattern, neutral in NEUTRAL:
        text = pattern.sub(neutral, text)
    return text


def comment(text: str, indent: str = "") -> list:
    text = neutral_text(ascii_text(" ".join(text.split())))
    return [f"{indent}# {ln}" for ln in textwrap.wrap(text, 128 - len(indent))] if text else []


def fnum(v: float) -> str:
    if math.isnan(v):
        return "nan"
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return repr(float(v))


# --- reading the library -----------------------------------------------------------------------------------------------------------------------
def load_library():
    mods = [importlib.import_module(m) for m in LIBRARY_MODULES]
    base = importlib.import_module("more_generic_models.vehicle_api.base")
    plan = importlib.import_module("more_generic_models.vehicle_api.plan_reference.base")
    surf = importlib.import_module("more_generic_models.vehicle_api.external_control.base")
    return mods, base, plan, surf


def find_class(mods, name):
    for m in mods:
        c = getattr(m, name, None)
        if dataclasses.is_dataclass(c):
            return c
    raise KeyError(f"no dataclass {name!r} in {[m.__name__ for m in mods]}")


def library_dir() -> Path:
    return Path(importlib.import_module("more_generic_models").__file__).resolve().parent


def library_commit() -> str:
    """The first 8 characters of the library's commit: the environment variable ``MGM_COMMIT`` (the commit of more_generic_models), else the git checkout beside the imported package,
    else the commit recorded by the installer, else empty."""
    import json
    import os
    import subprocess
    env = os.environ.get("MGM_COMMIT", "").strip()
    if env:
        return env[:8]
    try:
        out = subprocess.run(["git", "-C", str(library_dir().parent), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        if out:
            return out[:8]
    except (OSError, subprocess.CalledProcessError):
        pass
    try:
        text = importlib.metadata.distribution("more_generic_models").read_text("direct_url.json")
        return json.loads(text).get("vcs_info", {}).get("commit_id", "")[:8] if text else ""
    except (importlib.metadata.PackageNotFoundError, ValueError):
        return ""


def library_version() -> str:
    """The version in the ``pyproject.toml`` beside the imported package (an unpacked tree), else the installed distribution's, followed by the
    library's commit (``0.1.0 @ 8a8aafdf``) when it is known."""
    version = None
    pp = library_dir().parent / "pyproject.toml"
    if pp.exists():
        m = re.search(r'^version\s*=\s*"([^"]+)"', pp.read_text(), re.M)
        if m:
            version = m.group(1)
    version = version or importlib.metadata.version("more_generic_models")
    commit = library_commit()
    return f"{version} @ {commit}" if commit else version


def collect(mods, base, plan, surf):
    """Orders (``base.order_types()``), reports (the families' ``REPORT_TYPES``) and manoeuvres (the classes a ``records`` entry of a field names)."""
    orders = {c.__name__: c for c in base.order_types()}
    report_names = set()
    for api in (plan.PlanReferenceApiBase, surf.ExternalControlApiBase):
        report_names.update(api.REPORT_TYPES)
    reports = {n: find_class(mods, n) for n in sorted(report_names)}
    maneuvers = {}
    for cls in [*orders.values(), *reports.values()]:
        for f in dataclasses.fields(cls):
            el = f.metadata.get("elements")
            if el and el["kind"] == "records":
                maneuvers.update({n: find_class(mods, n) for n in el["of"]})
    return dict(sorted(orders.items())), reports, dict(sorted(maneuvers.items()))


# --- field mapping -----------------------------------------------------------------------------------------------------------------------------
class Gaps(list):
    pass


UNKNOWN = []        # fields whose unit or frame the library states as unknown / mixed / record
OPTIONAL_FIELDS = []


def _base_of(names, classes):
    """The name of the union message of a set of classes: their common base class, minus a ``Fields`` suffix."""
    bases = set.intersection(*[set(c.__mro__) for c in classes]) - {object}
    bases = [b for b in classes[0].__mro__ if b in bases and dataclasses.is_dataclass(b)]
    if not bases:
        raise TypeError(f"no common base dataclass for {names}")
    return bases[0].__name__.removesuffix("Fields")


def _camel(names):
    return "".join(p.capitalize() for n in names for p in n.split("_"))


def _pair(types, names, where):
    """A generated entry message for the entries ``types`` at the positions ``names`` (the field's ``entry_names``). Rule: the message is named by its
    position names in CamelCase (``('north', 'east')`` -> ``NorthEast``), its fields are those names; two fields that give one name but other types stop the generator."""
    if names is None or len(names) != len(types):
        raise TypeError(f"{where}: a tuple entry of {len(types)} positions needs `entry_names` of that length in the library, got {names!r}")
    flds = []
    for t, n in zip(types, names):
        if t not in SCALARS:
            raise TypeError(f"{where}: tuple entry type {t!r} cannot be mapped")
        flds.append({"type": SCALARS[t], "name": n})
    name = _camel(names)
    ENTRY_SOURCES.setdefault(name, set()).add(where)
    if ENTRIES.setdefault(name, flds) != flds:
        raise TypeError(f"{where}: entry message {name} would have two different definitions")
    return name


def _names_note(f, what):
    names = f.metadata.get("entry_names")
    return f"{what}: {', '.join(names)}" if names else None


def map_type(cls, f, hint, mods, where):
    """(ros type, optional-default marker) from the declaration alone: the annotation, else the ``elements`` entry; anything else raises."""
    import typing
    el = f.metadata.get("elements")
    origin, args = typing.get_origin(hint), typing.get_args(hint)
    if origin is typing.Union and type(None) in args:         # Optional[X]: absence (None) is the field's default
        hint = next(a for a in args if a is not type(None))
        origin, args = typing.get_origin(hint), typing.get_args(hint)
    if el:
        k = el["kind"]
        if k == "vector":
            return f"{DTYPES[el['dtype']]}[{el['length']}]", _names_note(f, "components in order")
        if k == "matrix":
            n = None if el["rows"] is None else el["rows"] * el["cols"]
            return (f"{DTYPES[el['dtype']]}[]" if n is None else f"{DTYPES[el['dtype']]}[{n}]"), f"matrix {el['rows'] or 'any number of'} x {el['cols']}, row-major; columns in order: {', '.join(f.metadata['entry_names'])}" if f.metadata.get("entry_names") else f"matrix {el['rows'] or 'any number of'} x {el['cols']}, row-major"
        if k == "square_matrix":
            sizes = el["size"] if isinstance(el["size"], tuple) else (el["size"],)
            top = max(sizes) ** 2
            return (f"{DTYPES[el['dtype']]}[<={top}]" if len(sizes) > 1 else f"{DTYPES[el['dtype']]}[{top}]"), \
                f"square matrix, row-major, size {' or '.join(map(str, sizes))}" + (f"; rows and columns in order: {', '.join(f.metadata['entry_names'])}" if f.metadata.get("entry_names") else "")
        if k == "records":
            classes = [find_class(mods, n) for n in el["of"]]
            return _base_of(el["of"], classes) + "[]", None
        if k == "any_order":
            return "Order", None
        if k == "open_mapping":
            vals = el["values"]
            if vals == ["any"] or vals == ("any",):
                return _pair((str, str), ("key", "text"), where) + "[]", "open mapping: values of any type, carried as text (their type is lost)"
            if all(v == "float" for v in vals):
                return _pair((str, float), ("key", "value"), where) + "[]", None
        raise TypeError(f"{where}: elements {el!r} cannot be mapped")
    if hint in SCALARS:
        if hint is int:
            return ("uint32" if f.metadata.get("unit") == "id" else "int64"), None
        return SCALARS[hint], None
    if origin is tuple and len(args) == 2 and args[1] is Ellipsis:
        a = args[0]
        if a in SCALARS:
            return SCALARS[a] + "[]", None
        if typing.get_origin(a) is tuple:
            return _pair(typing.get_args(a), f.metadata.get("entry_names"), where) + "[]", None
        if dataclasses.is_dataclass(a):
            REFERENCED.setdefault(a.__name__, a)
            return a.__name__ + "[]", None
    if origin is tuple and args and Ellipsis not in args and all(a is float for a in args):
        return f"float64[{len(args)}]", _names_note(f, "components in order")
    if origin is dict and args == (str, float):
        return _pair((str, float), ("key", "value"), where) + "[]", None
    raise TypeError(f"{where}: annotation {hint!r} has no mapping and no `elements` entry in the library (a gap in more_generic_models, not worked around here)")


ENTRIES = {}
ENTRY_SOURCES = {}      # entry message name -> the "Class.field" places whose tuple or mapping it stands for
REFERENCED = {}


def unset_text(f, where, class_label):
    """What an empty optional field means: the field's ``when_unset`` member, or the statement that the library declares none."""
    w = f.metadata.get("when_unset")
    if w is None:
        NO_MEANING_FIELDS.append(f"{class_label}.{f.name}")
        return NO_MEANING
    if w not in UNSET_TEXT:
        raise TypeError(f"{where}: when_unset {w!r} is not known to the generator")
    return UNSET_TEXT[w]


_NO_VALUE = object()


def _absence(kind, f, meaning, library_default=_NO_VALUE):
    """The ``absence`` record: ``kind``, the prose ``meaning``, the library's own ``when_unset`` word where it gives one, and the library's default as a
    number (``.inf``, ``.nan``), a list of numbers, or null for None."""
    out = {"kind": kind, "meaning": meaning}
    if f.metadata.get("when_unset") is not None:
        out["when_unset"] = f.metadata["when_unset"]
    if library_default is not _NO_VALUE:
        out["library_default"] = library_default
    return out


def field_lines(cls, gaps, skip=("t",), label=None, unknown=None, report=False):
    """One record per field of ``cls``: ``type``, ``name``, and where they apply ``default``, ``absence``, ``shape``, ``unit``, ``frame``, ``text``, ``gap``."""
    import typing
    unknown = UNKNOWN if unknown is None else unknown
    class_label = label or cls.__name__
    out = []
    hints = typing.get_type_hints(cls)
    mods = [importlib.import_module(m) for m in LIBRARY_MODULES]
    for f in dataclasses.fields(cls):
        if f.name in skip:
            continue
        where = f"{cls.__name__}.{f.name}"
        hint = hints[f.name]
        ros, shape_note = map_type(cls, f, hint, mods, where)
        default = None
        dval = f.default if f.default is not dataclasses.MISSING else (f.default_factory() if f.default_factory is not dataclasses.MISSING else dataclasses.MISSING)
        scalar = hint in SCALARS
        if scalar and f.default is not dataclasses.MISSING:
            d = f.default
            default = float(d) if hint is float else bool(d is True) if hint is bool else int(d) if hint is int else str(d)
            if (hint is str and d == "") or (hint is int and d == 0) or (hint is float and d == 0.0 and not math.copysign(1, d) < 0):
                default = None
        elif scalar and f.default_factory is not dataclasses.MISSING:
            raise TypeError(f"{where}: a default factory on a scalar field")
        absence = None
        optional_array = (dval is None) or (isinstance(dval, np.ndarray) and not np.all(np.isfinite(dval)))
        nonfinite = scalar and default is not None and (math.isnan(default) or math.isinf(default)) if isinstance(default, float) else False
        if optional_array and report:         # a report has no optional field: the fixed array of NaN is the absence
            if dval is None:
                raise TypeError(f"{where}: a report field with default None (a gap in more_generic_models: a report states absence as NaN)")
            meaning = unset_text(f, where, class_label)
            absence = _absence("absent_array", f, meaning)
            OPTIONAL_FIELDS.append(f"{class_label}.{f.name}: {ros}, absent = NaN, {meaning}")
        elif optional_array:                  # None, or an all-NaN vector: empty = the library's default (the ros array is bounded)
            n = ros[ros.index("[") + 1:-1].lstrip("<=") if "[" in ros and not ros.endswith("[]") else None
            if n is not None:
                ros = f"float64[<={n}]"
            shown = "None" if dval is None else "[" + ", ".join("nan" if np.isnan(x) else fnum(x) for x in dval) + "]"
            meaning = unset_text(f, where, class_label)
            absence = _absence("optional_array", f, meaning, None if dval is None else [float(x) for x in dval])
            OPTIONAL_FIELDS.append(f"{class_label}.{f.name}: {ros}, library default {shown}, empty = {meaning}")
        if nonfinite and report:
            meaning = unset_text(f, where, class_label)
            absence = _absence("absent_scalar", f, meaning, float(default))
            OPTIONAL_FIELDS.append(f"{class_label}.{f.name}: {ros}, absent = {fnum(default)}, {meaning}")
            default = None
        elif nonfinite:
            meaning = unset_text(f, where, class_label)
            ros = "float64[<=1]"
            absence = _absence("optional_scalar", f, meaning, float(default))
            OPTIONAL_FIELDS.append(f"{class_label}.{f.name}: {ros}, library default {fnum(default)}, empty = {meaning}")
            default = None
        meta = f.metadata
        unit, frame, mdoc = meta.get("unit"), meta.get("frame"), meta.get("doc")
        rec = {"type": ros, "name": f.name}
        if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING:
            rec["required"] = True
        if default is not None:
            rec["default"] = default
        if absence:
            rec["absence"] = absence
        if shape_note:
            rec["shape"] = shape_note
        if unit:
            rec["unit"] = unit
        if frame and frame != "none":
            rec["frame"] = frame
        if mdoc:
            text = neutral_text(" ".join(ascii_text(mdoc).split()))
            rec["text"] = text
        for what, val in (("unit", unit), ("frame", frame)):
            if val in ("unknown", "mixed", "record"):
                unknown.append(f"{class_label}.{f.name}: {what} {val}")
        if "unit" not in meta:
            rec["gap"] = True
            gaps.append(f"{class_label}.{f.name}: unit and frame")
        out.append(rec)
    return out


NO_DOC = []


def doc_of(cls):
    import inspect
    doc = inspect.getdoc(cls) or ""
    if not doc or doc.startswith(cls.__name__ + "("):          # a dataclass with no docstring gets its signature as __doc__
        NO_DOC.append(cls.__name__)
        return "GAP: the library gives no description of this class."
    return neutral_text(ascii_text(" ".join(doc.split())))


ENTRY_DOC = "An entry of a library tuple or mapping: one field per position, named by the library's entry_names (a mapping's entry is key and value)."
UNION_KIND_TEXT = "the class name of the member that is set"
MANEUVER_DOC = "One manoeuvre of a plan: exactly one member is set, named by kind (ROS interfaces cannot be recursive or polymorphic)."
ORDER_DOC = "One order: exactly one member is set, named by kind. ValidateOrder is a service of its own (an order that holds any order cannot be a member)."
REPORT_STAMP = [
    {"type": "std_msgs/Header", "name": "header", "text": "stamp = t rounded to ns; frame_id map_ned for positions"},
    {"type": "uint64", "name": "stream_seq", "text": "publication counter per vehicle across all report types (restores the drain order)"},
]
T_TEXT = "the sample instant on the scenario clock, exactly"
CHILD_FRAME = {"type": "string", "name": "child_frame_id", "after": "t", "text": "frame of the body vectors, <vehicle>/base_link_fsd (FRD), set by the bridge"}
SERVICES = [
    {"name": "SendOrder",
     "doc": ["Hand an order to the vehicle. The response comes at once; the vehicle's answer is the OrderReply on the order_reply topic.",
             "A malformed order gives order_id = 0 and the library's text in error (no id is used)."],
     "request": [{"type": "Order", "name": "order"}],
     "response": [{"type": "uint32", "name": "order_id"}, {"type": "string", "name": "error"},
                  {"type": "string", "name": "code", "text": "a key of the library's refusal codes; empty when none"}]},
    {"name": "CheckOrder",
     "doc": ["Would the vehicle take this order at send time. Nothing is queued and no id is used."],
     "request": [{"type": "Order", "name": "order"}],
     "response": [{"type": "bool", "name": "takes"}, {"type": "string", "name": "reason"},
                  {"type": "string", "name": "code", "text": "a key of the library's refusal codes; empty when the order is taken"}]},
    {"name": "ValidateOrder",
     "doc": ["Send a ValidateOrder: asks whether the vehicle would take the order as it is now, nothing is applied. Answered by an OrderReply."],
     "request": [{"type": "Order", "name": "order"}],
     "response": [{"type": "uint32", "name": "order_id"}, {"type": "string", "name": "error"}, {"type": "string", "name": "code"}]},
    {"name": "Describe",
     "doc": ["What the vehicle's API offers. Reads only; never sends a QueryCapabilities."],
     "request": [],
     "response": [{"type": "string", "name": "vehicle"}, {"type": "string", "name": "model"},
                  {"type": "string[]", "name": "topics", "text": "the library's names of the reports and channels"},
                  {"type": "string[]", "name": "report_topics", "text": "the same as topic names"},
                  {"type": "bool", "name": "has_capabilities"}, {"type": "CapabilitiesReport", "name": "capabilities"}]},
]
ACTIONS = [
    {"name": "ExecutePlan",
     "doc": ["Run a plan: built only from StartPlan, PlanStateReport and StopPlan. The definition is here; the server is a later stage."],
     "goal": [{"type": "StartPlan", "name": "start"}],
     "result": [{"type": "uint32", "name": "order_id"},
                {"type": "string", "name": "outcome", "text": "SUCCEEDED, FAILED, ABORTED, CANCELLED, REPLACED, REFUSED or RESET"},
                {"type": "string", "name": "reason"}, {"type": "PlanStateReport", "name": "last"}],
     "feedback": [{"type": "PlanStateReport", "name": "state"}]},
]


def model() -> dict:
    """The definition, as a mapping, from the library found on the Python path."""
    mods, base, plan, surf = load_library()
    orders, reports, maneuvers = collect(mods, base, plan, surf)
    gaps = Gaps()
    NO_DOC.clear()
    UNKNOWN.clear()
    OPTIONAL_FIELDS.clear()
    NO_MEANING_FIELDS.clear()
    REPORTS.clear()
    ENTRIES.clear()
    ENTRY_SOURCES.clear()
    REFERENCED.clear()
    msgmod = importlib.import_module("more_generic_models.vehicle_api.messages")
    if set(msgmod.UNSET_MEANINGS) != set(UNSET_TEXT):
        raise TypeError(f"UNSET_MEANINGS of the library {msgmod.UNSET_MEANINGS} differ from the exporter's texts {sorted(UNSET_TEXT)}")
    messages = []
    order_fields = {}
    shared = {**orders, **maneuvers}          # a class that is both an order and a manoeuvre is one message (the manoeuvre's class wins, as it always did)
    for name, cls in shared.items():
        roles = [r for r, group in (("order", orders), ("maneuver", maneuvers)) if name in group]
        if any(f.metadata.get("elements", {}).get("kind") == "any_order" for f in dataclasses.fields(cls)):
            continue                      # an order that holds any order is a service (ValidateOrder), not a member of Order
        order_fields[name] = field_lines(cls, gaps, skip=())
        messages.append({"name": name, "roles": roles, "doc": doc_of(cls), "fields": order_fields[name]})
    for name, cls in reports.items():
        flds = field_lines(cls, gaps, skip=(), report=True)
        if dataclasses.fields(cls)[0].name != "t":
            raise TypeError(f"{name}: first field is not t")
        flds[0]["text"] = T_TEXT
        env = [dict(r) for r in REPORT_STAMP] + ([dict(CHILD_FRAME)] if name == "EstimatedStateReport" else [])
        messages.append({"name": name, "roles": ["report"], "doc": doc_of(cls), "envelope": env, "fields": flds})
    done = {m["name"] for m in messages}
    while any(n not in done for n in REFERENCED):          # records the fields hold (PartAction)
        for n, c in sorted(REFERENCED.items()):
            if n not in done:
                messages.append({"name": n, "roles": ["record"], "doc": doc_of(c), "fields": field_lines(c, gaps, skip=())})
                done.add(n)
    for n, flds in sorted(ENTRIES.items()):
        messages.append({"name": n, "roles": ["entry"], "from_tuple_of": sorted(ENTRY_SOURCES[n]), "doc": ENTRY_DOC, "frame_note": False, "fields": flds})
    unions = [{"name": _base_of(list(maneuvers), list(maneuvers.values())), "doc": MANEUVER_DOC, "selector": "kind", "selector_text": UNION_KIND_TEXT,
               "members": list(maneuvers)},
              {"name": "Order", "doc": ORDER_DOC, "selector": "kind", "selector_text": UNION_KIND_TEXT, "members": list(order_fields)}]
    gaps.extend(f"{n}: class docstring" for n in sorted(set(NO_DOC)))
    unknown = sorted(set(UNKNOWN))
    library = library_version()
    REPORTS["metadata_gaps.txt"] = (
        "# Fields whose unit or frame the library does not state (marked GAP in the .msg comments), and fields whose unit or frame the library itself\n"
        "# states as unknown, mixed or record (written as given in the .msg comments). Generated.\n"
        f"# more_generic_models {library}: {len(set(gaps))} missing, {len(unknown)} stated unknown by the library.\n"
        "# missing (the library gives no metadata for the field):\n" + "\n".join(sorted(set(gaps))) + "\n"
        "# stated unknown by the library (unit or frame is unknown, mixed or record):\n" + "\n".join(unknown) + "\n")
    REPORTS["unrepresentable_defaults.txt"] = (
        "# Library defaults that a rosidl .msg cannot carry (NaN, inf): each such field is an optional field (a bounded array of at most one value, or at most\n"
        "# N for a vector), empty = the library's default. Generated.\n"
        f"# more_generic_models {library}: {len(set(OPTIONAL_FIELDS))} entries.\n" + "\n".join(sorted(set(OPTIONAL_FIELDS))) + "\n"
        f"# optional fields for which the library declares no meaning of the default ({len(set(NO_MEANING_FIELDS))}):\n" + "\n".join(sorted(set(NO_MEANING_FIELDS))) + "\n")
    return {"frame_note": FRAME_NOTE, "messages": messages, "unions": unions, "services": SERVICES, "actions": ACTIONS}


HEADER = """# The vehicle API as data: every order, manoeuvre, report, record, union, service and action of the vehicle API, with its fields.
# Read by tools/generate_interfaces.py of more_interfaces (which writes the .msg, .srv and .action files from this file alone) and by the contract's loader.
# The contract version is not here: it is `contract_version` in rows.yaml.
#
# frame_note   the sentence added to the comment of every message that does not say `frame_note: false`.
# messages     `roles` is a list of order, maneuver, report, record, entry: a class that is both an order and a manoeuvre is one message with both roles.
#              A message with role `entry` stands for a tuple or mapping field of the library (no class of its own): `from_tuple_of` lists the
#              Class.field places. `ValidateOrder` is an order class of the library that appears only as a service, never as a message.
#              `envelope` lists the fields that exist on the ROS side only (a report's header and stream_seq, the frame of the body vectors). They
#              come before `fields` in the generated message, except a field with `after: <name>`, which is placed right after that field of `fields`.
#              Everything in `fields` is a field of the library's class, in the library's order (a report's first field is `t`).
# unions       a message with a text field `selector` (the name of the member that is set) and one optional (`[<=1]`) member per name in `members`,
#              named in snake case after the member.
# services     `request` and `response` fields; actions: `goal`, `result` and `feedback`. `doc` is a list of comment lines.
# A field has `type` (a ROS type, `[]` an unbounded array, `[N]` fixed, `[<=N]` bounded) and `name`, and where they apply:
#   required   true when the library declares no default: the sender must give the value. A field with neither `required` nor `default` has the type's zero;
#   default    the value a generated field starts with (absent when the library's default is the type's zero);
#   absence    kind optional_scalar | optional_array (an order: empty = absent), absent_scalar | absent_array (a report: NaN = absent); `meaning`
#              (prose); `when_unset` (the library's own word, absent where the library gives none); `library_default` (the library's default as a number,
#              a list of numbers or null for None; absent for absent_array);
#   shape      the note on how a vector or matrix is laid out;  unit, frame, text   the unit, the frame and one line of text;
#   gap        true when the library gave no unit and frame for the field.
"""


def dump(data) -> str:
    import yaml

    class Plain(yaml.SafeDumper):
        def ignore_aliases(self, data):
            return True

    return HEADER + yaml.dump(data, Dumper=Plain, sort_keys=False, width=1000, allow_unicode=False, default_flow_style=False)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="the definition file to write")
    ap.add_argument("--report-dir", help="also write the lists of unstated units, frames and defaults into this folder")
    a = ap.parse_args(argv)
    data = model()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(dump(data))
    if a.report_dir:
        Path(a.report_dir).mkdir(parents=True, exist_ok=True)
        for name, text in REPORTS.items():
            (Path(a.report_dir) / name).write_text(text)
    print(f"wrote {a.out}: {len(data['messages'])} messages, {len(data['unions'])} unions, {len(data['services'])} services, {len(data['actions'])} actions, "
          f"from more_generic_models {library_version()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
