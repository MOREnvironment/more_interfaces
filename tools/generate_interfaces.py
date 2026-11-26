#!/usr/bin/env python3
"""Generate the ROS 2 interface files of the vehicle API from the simulation library's order and report classes.

The library (``more_generic_models``) is imported as an installed package; its version is stated in every generated file. The output is
deterministic: the same classes give the same bytes. ``python tools/generate_interfaces.py`` writes ``msg/``, ``srv/``, ``action/`` and
the stamp ``GENERATED_FROM`` (the library version); ``--check`` writes nothing and fails when a committed file differs.

Field types are read from the library's declaration alone: the field's annotation (``float``, ``int``, ``bool``, ``str``, ``tuple[str, ...]``,
``tuple[tuple[str, float], ...]``, ``dict[str, float]``, a dataclass) or, where Python cannot say it, the ``elements`` entry of the field's metadata
(``vector``, ``matrix``, ``square_matrix``, ``records``, ``any_order``, ``open_mapping``); orders come from ``base.order_types()``. A field that can be
mapped by neither stops the generator (an MGM gap is reported, not worked around). A tuple entry gets a generated message named by its entry types
(CamelCase of the library's ``entry_names``, ``NorthEast``) with those names as fields; a mapping's entry is ``KeyValue`` / ``KeyText``. An ``int`` is ``uint32`` when its unit is ``id``, else ``int64``.
Absence differs by direction. In an order, a field whose default is NaN or inf is an optional field (see ``UNSET_TEXT``): ``float64[<=1]``, empty = the
library's default; an array whose default is all NaN, or None, is ``float64[<=N]``, empty = that default, otherwise the full array. In a report
there is no optional field: a float is a plain ``float64`` and a matrix a fixed-size array, absence is NaN (a report field of default None stops the
generator: an MGM gap). What an absent value means is the field's ``when_unset``; where the library gives none, the comment says so. A field with no
default (the order reference ``origin_lat``, ``origin_lon``) is never optional and keeps the library's field order.
Units, frames and notes are read from the field's ``metadata`` (``unit``, ``frame``, ``doc``) when the library gives them and go into the field comment;
a value the library states as ``unknown`` / ``mixed`` / ``record`` is written as given and listed in the report ``metadata_gaps.txt`` (``--report-dir``) as stated unknown by the
library. Where the library gives no metadata at all, the comment carries the marker ``GAP`` and the field is listed there as missing.
The version of the library is read from the ``pyproject.toml`` next to the imported package, else from the installed distribution.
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
MGM_MODULES = ("more_generic_models.vehicle_api.messages", "more_generic_models.vehicle_api.plan_reference.messages",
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
    mods = [importlib.import_module(m) for m in MGM_MODULES]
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
    """The first 8 characters of the library's commit: the environment variable ``MGM_COMMIT``, else the git checkout beside the imported package,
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
        flds.append((SCALARS[t], n, None, ""))
    name = _camel(names)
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
    raise TypeError(f"{where}: annotation {hint!r} has no mapping and no `elements` entry in the library (an MGM gap, not to be worked around here)")


ENTRIES = {}
REFERENCED = {}


def unset_text(f, where, owner_name):
    """What an empty optional field means: the field's ``when_unset`` member, or the statement that the library declares none."""
    w = f.metadata.get("when_unset")
    if w is None:
        NO_MEANING_FIELDS.append(f"{owner_name}.{f.name}")
        return NO_MEANING
    if w not in UNSET_TEXT:
        raise TypeError(f"{where}: when_unset {w!r} is not known to the generator")
    return UNSET_TEXT[w]


def field_lines(cls, gaps, skip=("t",), owner=None, unknown=None, report=False):
    import typing
    unknown = UNKNOWN if unknown is None else unknown
    owner_name = owner or cls.__name__
    """(ros type, name, default text, comment) per field of ``cls``."""
    out = []
    hints = typing.get_type_hints(cls)
    mods = [importlib.import_module(m) for m in MGM_MODULES]
    for f in dataclasses.fields(cls):
        if f.name in skip:
            continue
        key = (cls.__name__, f.name)
        where = f"{cls.__name__}.{f.name}"
        hint = hints[f.name]
        ros, shape_note = map_type(cls, f, hint, mods, where)
        default = None
        dval = f.default if f.default is not dataclasses.MISSING else (f.default_factory() if f.default_factory is not dataclasses.MISSING else dataclasses.MISSING)
        scalar = hint in SCALARS
        if scalar and f.default is not dataclasses.MISSING:
            d = f.default
            default = fnum(d) if hint is float else ("true" if d is True else "false") if hint is bool else (repr(int(d)) if hint is int else f'"{d}"')
            if (hint is str and d == "") or (hint is int and d == 0) or (hint is float and d == 0.0 and not math.copysign(1, d) < 0):
                default = None
        elif scalar and f.default_factory is not dataclasses.MISSING:
            raise TypeError(f"{where}: a default factory on a scalar field")
        notes = []
        optional_array = (dval is None) or (isinstance(dval, np.ndarray) and not np.all(np.isfinite(dval)))
        if optional_array and report:         # a report has no optional field: the fixed array of NaN is the absence
            if dval is None:
                raise TypeError(f"{where}: a report field with default None (an MGM gap: a report states absence as NaN)")
            meaning = unset_text(f, where, owner_name)
            notes.append(f"absent: every entry NaN, {meaning}")
            OPTIONAL_FIELDS.append(f"{owner_name}.{f.name}: {ros}, absent = NaN, {meaning}")
        elif optional_array:                  # None, or an all-NaN vector: empty = the library's default (the ros array is bounded)
            n = ros[ros.index("[") + 1:-1].lstrip("<=") if "[" in ros and not ros.endswith("[]") else None
            if n is not None:
                ros = f"float64[<={n}]"
            shown = "None" if dval is None else "[" + ", ".join("nan" if np.isnan(x) else fnum(x) for x in dval) + "]"
            meaning = unset_text(f, where, owner_name)
            notes.append(f"optional: empty = {meaning}; otherwise the full array. MGM default {shown}")
            OPTIONAL_FIELDS.append(f"{owner_name}.{f.name}: {ros}, MGM default {shown}, empty = {meaning}")
        if shape_note:
            notes.append(shape_note)
        if scalar and default is not None and ("nan" in default or "inf" in default) and report:
            meaning = unset_text(f, where, owner_name)
            notes.append(f"absent: {default}, {meaning}")
            OPTIONAL_FIELDS.append(f"{owner_name}.{f.name}: {ros}, absent = {default}, {meaning}")
            default = None
        elif scalar and default is not None and ("nan" in default or "inf" in default):
            meaning = unset_text(f, where, owner_name)
            ros = "float64[<=1]"
            notes.append(f"optional: empty = {meaning}; send one value to set it. MGM default {default}")
            OPTIONAL_FIELDS.append(f"{owner_name}.{f.name}: {ros}, MGM default {default}, empty = {meaning}")
            default = None
        meta = f.metadata
        unit, frame, mdoc = meta.get("unit"), meta.get("frame"), meta.get("doc")
        if unit:
            notes.append(f"unit: {unit}")
        if frame and frame != "none":
            notes.append(f"frame: {frame}")
        if mdoc:
            notes.append(neutral_text(" ".join(ascii_text(mdoc).split())))
        for what, val in (("unit", unit), ("frame", frame)):
            if val in ("unknown", "mixed", "record"):
                unknown.append(f"{owner_name}.{f.name}: {what} {val}")
        if "unit" not in meta:
            notes.append("GAP: unit and frame not given by the library")
            gaps.append(f"{owner_name}.{f.name}: unit and frame")
        out.append((ros, f.name, default, "; ".join(notes)))
    return out


def render_fields(fields, with_defaults=True):
    lines = []
    for ros, name, default, note in fields:
        decl = f"{ros} {name}" + (f" {default}" if default is not None and with_defaults else "")
        lines.append(decl + (f"  # {note}" if note else ""))
    return lines


def msg_text(name, doc, fields, library, preamble=(), helper=False):
    lines = [f"# {name}: generated by tools/generate_interfaces.py from more_generic_models {library}. Do not edit."]
    lines += comment(doc) + (["#"] + comment(FRAME_NOTE) if not helper else []) + list(preamble)
    lines += render_fields(fields)
    return "\n".join(lines) + "\n"


NO_DOC = []


def doc_of(cls):
    import inspect
    doc = inspect.getdoc(cls) or ""
    if not doc or doc.startswith(cls.__name__ + "("):          # a dataclass with no docstring gets its signature as __doc__
        NO_DOC.append(cls.__name__)
        return "GAP: the library gives no description of this class."
    return doc


def generate() -> dict:
    mods, base, plan, surf = load_library()
    orders, reports, maneuvers = collect(mods, base, plan, surf)
    version = library_version()
    library = version
    gaps = Gaps()
    files = {}
    NO_DOC.clear()
    UNKNOWN.clear()
    OPTIONAL_FIELDS.clear()
    NO_MEANING_FIELDS.clear()
    REPORTS.clear()

    ENTRIES.clear()
    REFERENCED.clear()
    msgmod = importlib.import_module("more_generic_models.vehicle_api.messages")
    if set(msgmod.UNSET_MEANINGS) != set(UNSET_TEXT):
        raise TypeError(f"UNSET_MEANINGS of the library {msgmod.UNSET_MEANINGS} differ from the generator's texts {sorted(UNSET_TEXT)}")
    order_fields = {}
    for name, cls in {**orders, **maneuvers}.items():
        if any(f.metadata.get("elements", {}).get("kind") == "any_order" for f in dataclasses.fields(cls)):
            continue                      # an order that holds any order is a service (ValidateOrder), not a member of Order
        order_fields[name] = field_lines(cls, gaps, skip=())
        files[f"msg/{name}.msg"] = msg_text(name, doc_of(cls), order_fields[name], library)

    for name, cls in reports.items():
        flds = field_lines(cls, gaps, skip=("t",), report=True)
        if dataclasses.fields(cls)[0].name != "t":
            raise TypeError(f"{name}: first field is not t")
        extra = [("string", "child_frame_id", None, "frame of the body vectors, <vehicle>/base_link_fsd (FRD), set by the bridge")] if name == "EstimatedStateReport" else []
        stamp = [("std_msgs/Header", "header", None, "stamp = t rounded to ns; frame_id map_ned for positions"),
                 ("uint64", "stream_seq", None, "publication counter per vehicle across all report types (restores the drain order)"),
                 ("float64", "t", None, "unit: s; the sample instant on the scenario clock, exactly")]
        files[f"msg/{name}.msg"] = msg_text(name, doc_of(cls), stamp + extra + flds, library)

    done = set(files)
    while any(f"msg/{n}.msg" not in done for n in REFERENCED):          # records the fields hold (PartAction)
        for n, c in sorted(REFERENCED.items()):
            if f"msg/{n}.msg" not in done:
                files[f"msg/{n}.msg"] = msg_text(n, doc_of(c), field_lines(c, gaps, skip=()), library)
                done.add(f"msg/{n}.msg")
    for n, flds in sorted(ENTRIES.items()):
        files[f"msg/{n}.msg"] = msg_text(n, "An entry of a library tuple or mapping: one field per position, named by the library's entry_names (a mapping's entry is key and value).", flds, library, helper=True)

    def union(uname, doc, members):
        flds = [("string", "kind", None, "the class name of the member that is set")] + [(f"{m}[<=1]", snake(m), None, "") for m in members]
        files[f"msg/{uname}.msg"] = msg_text(uname, doc, flds, library)

    union(_base_of(list(maneuvers), list(maneuvers.values())), "One manoeuvre of a plan: exactly one member is set, named by kind (ROS interfaces cannot be recursive or polymorphic).", list(maneuvers))
    union("Order", "One order: exactly one member is set, named by kind. ValidateOrder is a service of its own (an order that holds any order cannot be a member).",
          list(order_fields))

    srv_head = "# {n}: generated by tools/generate_interfaces.py from more_generic_models {v}. Do not edit.\n"
    files["srv/SendOrder.srv"] = (srv_head.format(n="SendOrder", v=library) +
        "# Hand an order to the vehicle. The response comes at once; the vehicle's answer is the OrderReply on the order_reply topic.\n"
        "# A malformed order gives order_id = 0 and the library's text in error (no id is used).\n"
        "Order order\n---\nuint32 order_id\nstring error\nstring code  # a key of the library's refusal codes; empty when none\n")
    files["srv/CheckOrder.srv"] = (srv_head.format(n="CheckOrder", v=library) +
        "# Would the vehicle take this order at send time. Nothing is queued and no id is used.\n"
        "Order order\n---\nbool takes\nstring reason\nstring code  # a key of the library's refusal codes; empty when the order is taken\n")
    files["srv/ValidateOrder.srv"] = (srv_head.format(n="ValidateOrder", v=library) +
        "# Send a ValidateOrder: asks whether the vehicle would take the order as it is now, nothing is applied. Answered by an OrderReply.\n"
        "Order order\n---\nuint32 order_id\nstring error\nstring code\n")
    files["srv/Describe.srv"] = (srv_head.format(n="Describe", v=library) +
        "# What the vehicle's API offers. Reads only; never sends a QueryCapabilities.\n"
        "---\nstring vehicle\nstring model\nstring[] topics  # the library's names of the reports and channels\n"
        "string[] report_topics  # the same as topic names\nbool has_capabilities\nCapabilitiesReport capabilities\n")
    files["action/ExecutePlan.action"] = (
        "# ExecutePlan: generated by tools/generate_interfaces.py from more_generic_models " + library + ". Do not edit.\n"
        "# Run a plan: built only from StartPlan, PlanStateReport and StopPlan. The definition is here; the server is a later stage.\n"
        "StartPlan start\n---\nuint32 order_id\n"
        "string outcome  # SUCCEEDED, FAILED, ABORTED, CANCELLED, REPLACED, REFUSED or RESET\nstring reason\nPlanStateReport last\n---\nPlanStateReport state\n")

    gaps.extend(f"{n}: class docstring" for n in sorted(set(NO_DOC)))
    unknown = sorted(set(UNKNOWN))
    gap_text = ("# Fields whose unit or frame the library does not state (marked GAP in the .msg comments), and fields whose unit or frame the library itself\n"
                "# states as unknown, mixed or record (written as given in the .msg comments). Generated.\n"
                f"# more_generic_models {library}: {len(set(gaps))} missing, {len(unknown)} stated unknown by the library.\n"
                "# missing (the library gives no metadata for the field):\n" + "\n".join(sorted(set(gaps))) + "\n"
                "# stated unknown by the library (unit or frame is unknown, mixed or record):\n" + "\n".join(unknown) + "\n")
    REPORTS["metadata_gaps.txt"] = gap_text
    REPORTS["unrepresentable_defaults.txt"] = (
        "# Library defaults that a rosidl .msg cannot carry (NaN, inf): each such field is an optional field (a bounded array of at most one value, or at most\n"
        "# N for a vector), empty = the library's default. Generated.\n"
        f"# more_generic_models {library}: {len(set(OPTIONAL_FIELDS))} entries.\n" + "\n".join(sorted(set(OPTIONAL_FIELDS))) + "\n"
        f"# optional fields for which the library declares no meaning of the default ({len(set(NO_MEANING_FIELDS))}):\n" + "\n".join(sorted(set(NO_MEANING_FIELDS))) + "\n")
    lines = ["# Generated by tools/generate_interfaces.py. Do not edit."]
    for d in ("msg", "srv", "action"):
        lines += [f'list(APPEND INTERFACE_FILES "{p}")' for p in sorted(files) if p.startswith(d + "/")]
    files["cmake/interface_files.cmake"] = "\n".join(lines) + "\n"
    return files


def committed_generated() -> set:
    """The interface files this generator wrote last time: the ones listed in ``cmake/interface_files.cmake``. The other files of ``msg/`` are
    written by hand and are not touched."""
    listing = ROOT / "cmake" / "interface_files.cmake"
    if not listing.exists():
        return set()
    return set(re.findall(r'list\(APPEND INTERFACE_FILES "([^"]+)"\)', listing.read_text()))


def stamp() -> str:
    return f"more_generic_models {library_version()}\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 when a committed file differs from a fresh generation")
    ap.add_argument("--report-dir", help="also write the lists of unstated units, frames and defaults into this folder (outside the package)")
    a = ap.parse_args(argv)
    files = generate()
    existing = committed_generated() | {"cmake/interface_files.cmake"}
    stale = sorted(existing - set(files))
    changed = sorted(p for p, t in files.items() if not (ROOT / p).exists() or (ROOT / p).read_text() != t)
    if a.check:
        for p in changed + [f"{p} (stale)" for p in stale]:
            print("differs:", p)
        return 1 if changed or stale else 0
    for p in stale:
        (ROOT / p).unlink()
    for p, t in files.items():
        (ROOT / p).parent.mkdir(exist_ok=True)
        (ROOT / p).write_text(t)
    (ROOT / "GENERATED_FROM").write_text(stamp())
    if a.report_dir:
        Path(a.report_dir).mkdir(parents=True, exist_ok=True)
        for name, text in REPORTS.items():
            (Path(a.report_dir) / name).write_text(text)
    print(f"wrote {len(files)} files from more_generic_models {library_version()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
