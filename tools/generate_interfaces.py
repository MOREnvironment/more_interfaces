#!/usr/bin/env python3
"""Generate the ROS 2 interface files of the vehicle API from the vehicle API definition file.

The definition file is ``data/vehicle_api.yaml`` of the vehicle contract (``more_vehicle_contract``). This generator reads that one file and nothing else:
it imports neither the simulation library nor the contract package. The output is deterministic: the same file gives the same bytes.

``python tools/generate_interfaces.py --definition <path> --contract-commit <sha>`` writes ``msg/``, ``srv/``, ``action/``, ``cmake/interface_files.cmake`` and
the stamp ``GENERATED_FROM`` (the contract commit that holds the file and the sha256 of the file). ``--check`` writes nothing and fails when a committed
file differs from a fresh generation (the first comment line of a file, which names the commit, is not compared); without ``--contract-commit`` it reads the
commit from ``GENERATED_FROM``.

The format of the file is described at the top of the file itself. In short: ``messages`` (each with ``role``, ``doc``, ``fields`` and for a report an
``envelope`` of ROS-only fields), ``unions`` (a selector text field and one optional member per name), ``services`` and ``actions``, and the ``frame_note``
sentence. A field is ``type`` and ``name`` with, where they apply, ``default``, ``absence``, ``shape``, ``unit``, ``frame``, ``text`` and ``gap``.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import re
import sys
import textwrap
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STAMP_NAME = "vehicle_api.yaml"
GAP_TEXT = "GAP: unit and frame not given by the library"
ABSENCE = {
    "optional_array": "optional: empty = {meaning}; otherwise the full array. default {library_default}",
    "optional_scalar": "optional: empty = {meaning}; send one value to set it. default {library_default}",
    "absent_array": "absent: every entry NaN, {meaning}",
    "absent_scalar": "absent: {library_default}, {meaning}",
}
FIELD_KEYS = {"type", "name", "required", "default", "absence", "shape", "unit", "frame", "text", "gap", "after", "mapping"}
MAPPINGS = {"parameter"}       # the words of the field key `mapping`
ABSENCE_KEYS = {"kind", "meaning", "when_unset", "library_default"}
MESSAGE_KEYS = {"name", "roles", "from_tuple_of", "doc", "frame_note", "envelope", "fields"}
ROLES = ("order", "maneuver", "report", "record", "entry")
UNION_KEYS = {"name", "doc", "selector", "selector_text", "members", "extension", "extension_members"}
SERVICE_KEYS = {"name", "doc", "request", "response"}
ACTION_KEYS = {"name", "doc", "goal", "result", "feedback"}
TOP_KEYS = {"frame_note", "messages", "unions", "services", "actions"}
OPTIONAL_TOP_KEYS = {"limits"}       # read by the contract (deployment parameters of its server); no type comes from it


class DefinitionError(ValueError):
    pass


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def comment(text: str) -> list:
    text = " ".join(text.split())
    return [f"# {ln}" for ln in textwrap.wrap(text, 128)] if text else []


def fnum(v: float) -> str:
    if math.isnan(v):
        return "nan"
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return repr(float(v))


# --- reading the file ----------------------------------------------------------------------------------------------------------------------------
def _only(mapping, allowed, where):
    if not isinstance(mapping, dict):
        raise DefinitionError(f"{where}: expected a mapping")
    extra = set(mapping) - allowed
    if extra:
        raise DefinitionError(f"{where}: unknown key {sorted(extra)}")


def _fields(raw, where):
    if not isinstance(raw, list):
        raise DefinitionError(f"{where}: expected a list of fields")
    names = set()
    for i, f in enumerate(raw):
        at = f"{where}[{i}]"
        _only(f, FIELD_KEYS, at)
        if not isinstance(f.get("type"), str) or not isinstance(f.get("name"), str):
            raise DefinitionError(f"{at}: a field has a type and a name")
        if f["name"] in names:
            raise DefinitionError(f"{at}: the field {f['name']!r} is written twice")
        names.add(f["name"])
        if "mapping" in f and f["mapping"] not in MAPPINGS:
            raise DefinitionError(f"{at}: mapping {f['mapping']!r} is not one of {sorted(MAPPINGS)}")
        a = f.get("absence")
        if a is not None:
            _only(a, ABSENCE_KEYS, f"{at} absence")
            if a.get("kind") not in ABSENCE:
                raise DefinitionError(f"{at}: absence kind {a.get('kind')!r} is not one of {sorted(ABSENCE)}")
    return raw


def read_definition(path) -> tuple:
    """(the definition as a mapping, sha256 of the file). The file is checked for its shape; a mistake names the place."""
    data = Path(path).read_bytes()
    if not data.isascii():
        raise DefinitionError("the definition file must be ASCII")
    d = yaml.safe_load(data)
    _only(d, TOP_KEYS | OPTIONAL_TOP_KEYS, "definition")
    missing = TOP_KEYS - set(d)
    if missing:
        raise DefinitionError(f"definition: missing {sorted(missing)}")
    seen = set()
    for m in d["messages"]:
        _only(m, MESSAGE_KEYS, f"message {m.get('name') if isinstance(m, dict) else m}")
        if not isinstance(m.get("roles"), list) or not m["roles"] or not set(m["roles"]) <= set(ROLES):
            raise DefinitionError(f"message {m['name']}: roles {m.get('roles')!r} is not a list of {ROLES}")
        if m["name"] in seen:
            raise DefinitionError(f"message {m['name']} is written twice")
        seen.add(m["name"])
        _fields(m["fields"], f"message {m['name']}.fields")
        envelope = _fields(m.get("envelope", []), f"message {m['name']}.envelope")
        for e in envelope:
            if "after" in e and e["after"] not in {f["name"] for f in m["fields"]}:
                raise DefinitionError(f"message {m['name']}: envelope field {e['name']!r} is placed after {e['after']!r}, which is no field")
        if any("after" in f for f in m["fields"]):
            raise DefinitionError(f"message {m['name']}: `after` belongs to an envelope field")
        if {f["name"] for f in envelope} & {f["name"] for f in m["fields"]}:
            raise DefinitionError(f"message {m['name']}: a field is both in the envelope and in fields")
    messages = set(seen)
    for u in d["unions"]:
        _only(u, UNION_KEYS, f"union {u.get('name') if isinstance(u, dict) else u}")
        if u["name"] in seen:
            raise DefinitionError(f"union {u['name']} has the name of another message or union")
        seen.add(u["name"])
        for member in u["members"]:
            if member not in messages:
                raise DefinitionError(f"union {u['name']}: member {member!r} is no message")
        if u.get("extension") is not None and u["extension"] not in messages:
            raise DefinitionError(f"union {u['name']}: the spare place {u['extension']!r} is no message")
        for member in u.get("extension_members") or []:
            if member not in messages:
                raise DefinitionError(f"union {u['name']}: extension member {member!r} is no message")
    named = set()
    for s in d["services"]:
        _only(s, SERVICE_KEYS, f"service {s.get('name')}")
        if s["name"] in named:
            raise DefinitionError(f"service {s['name']} is written twice")
        named.add(s["name"])
        _fields(s["request"], f"service {s['name']}.request")
        _fields(s["response"], f"service {s['name']}.response")
    named = set()
    for a in d["actions"]:
        _only(a, ACTION_KEYS, f"action {a.get('name')}")
        if a["name"] in named:
            raise DefinitionError(f"action {a['name']} is written twice")
        named.add(a["name"])
        for part in ("goal", "result", "feedback"):
            _fields(a[part], f"action {a['name']}.{part}")
    return d, hashlib.sha256(data).hexdigest()


# --- writing the files ---------------------------------------------------------------------------------------------------------------------------
def default_text(f) -> str:
    base = f["type"].split("[")[0]
    v = f["default"]
    if base == "float64":
        return fnum(float(v))
    if base == "bool":
        return "true" if v else "false"
    if base in ("int64", "uint32"):
        return repr(int(v))
    if base == "string":
        return f'"{v}"'
    raise DefinitionError(f"field {f['name']}: a default on type {f['type']}")


def number_text(v) -> str:
    """The library's default as the comment states it: a number, a list of numbers, or None."""
    if v is None:
        return "None"
    if isinstance(v, list):
        return "[" + ", ".join(fnum(float(x)) for x in v) + "]"
    return fnum(float(v))


def note_of(f) -> str:
    notes = []
    a = f.get("absence")
    if a:
        notes.append(ABSENCE[a["kind"]].format(meaning=a["meaning"], library_default=number_text(a.get("library_default"))))
    if f.get("shape"):
        notes.append(f["shape"])
    if f.get("unit"):
        notes.append(f"unit: {f['unit']}")
    if f.get("frame"):
        notes.append(f"frame: {f['frame']}")
    if f.get("text"):
        notes.append(f["text"])
    if f.get("gap"):
        notes.append(GAP_TEXT)
    return "; ".join(notes)


def render_fields(fields) -> list:
    lines = []
    for f in fields:
        decl = f"{f['type']} {f['name']}" + (f" {default_text(f)}" if "default" in f else "")
        note = note_of(f)
        lines.append(decl + (f"  # {note}" if note else ""))
    return lines


def head(name: str, source: str) -> str:
    return f"# {name}: generated by tools/generate_interfaces.py from {source}. Do not edit."


def placed(m) -> list:
    """The fields of a message in the order they are written: the envelope fields first, then the fields; an envelope field with ``after`` follows that field."""
    first = [f for f in m.get("envelope", []) if "after" not in f]
    out = []
    for f in m["fields"]:
        out.append(f)
        out += [e for e in m.get("envelope", []) if e.get("after") == f["name"]]
    return first + out


def msg_text(m, frame_note, source) -> str:
    lines = [head(m["name"], source)] + comment(m["doc"])
    if m.get("frame_note", True):
        lines += ["#"] + comment(frame_note)
    lines += render_fields(placed(m))
    return "\n".join(lines) + "\n"


def union_text(u, frame_note, source) -> str:
    fields = [{"type": "string", "name": u["selector"], "text": u["selector_text"]}] + [{"type": f"{n}[<=1]", "name": snake(n)} for n in u["members"]]
    if u.get("extension"):
        fields.append({"type": f"{u['extension']}[<=1]", "name": "extension"})
    return msg_text({"name": u["name"], "doc": u["doc"], "fields": fields}, frame_note, source)


def generate(definition: dict, source: str) -> dict:
    """The generated files by relative path. ``source`` is the text of the first comment line after the name: where the files come from."""
    files = {}
    note = definition["frame_note"]
    for m in definition["messages"]:
        files[f"msg/{m['name']}.msg"] = msg_text(m, note, source)
    for u in definition["unions"]:
        files[f"msg/{u['name']}.msg"] = union_text(u, note, source)
    for s in definition["services"]:
        lines = [head(s["name"], source)] + [f"# {ln}" for ln in s["doc"]] + render_fields(s["request"]) + ["---"] + render_fields(s["response"])
        files[f"srv/{s['name']}.srv"] = "\n".join(lines) + "\n"
    for a in definition["actions"]:
        lines = ([head(a["name"], source)] + [f"# {ln}" for ln in a["doc"]] + render_fields(a["goal"]) + ["---"] + render_fields(a["result"]) + ["---"] +
                 render_fields(a["feedback"]))
        files[f"action/{a['name']}.action"] = "\n".join(lines) + "\n"
    lines = ["# Generated by tools/generate_interfaces.py. Do not edit."]
    for d in ("msg", "srv", "action"):
        lines += [f'list(APPEND INTERFACE_FILES "{p}")' for p in sorted(files) if p.startswith(d + "/")]
    files["cmake/interface_files.cmake"] = "\n".join(lines) + "\n"
    return files


def source_text(commit: str) -> str:
    return f"the vehicle API definition of more_vehicle_contract {commit[:8]}"


def stamp(commit: str, digest: str) -> str:
    return f"more_vehicle_contract {commit}\n{STAMP_NAME} sha256 {digest}\n"


def read_stamp(root=ROOT) -> tuple:
    """(contract commit, sha256 of the definition file) from ``GENERATED_FROM``."""
    first, second = (root / "GENERATED_FROM").read_text().splitlines()[:2]
    return first.split()[1], second.split()[2]


def committed_generated() -> set:
    """The interface files this generator wrote last time: the ones listed in ``cmake/interface_files.cmake``. The other files of ``msg/`` are
    written by hand and are not touched."""
    listing = ROOT / "cmake" / "interface_files.cmake"
    if not listing.exists():
        return set()
    return set(re.findall(r'list\(APPEND INTERFACE_FILES "([^"]+)"\)', listing.read_text()))


def without_first_line(text: str) -> str:
    return text.split("\n", 1)[1] if "\n" in text else ""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--definition", required=True, help="the definition file (data/vehicle_api.yaml of the contract)")
    ap.add_argument("--contract-commit", help="the contract commit that holds the file (written to GENERATED_FROM and the first line of each file)")
    ap.add_argument("--out-dir", help="write the files under this folder instead of the repository (a scratch comparison)")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 when a committed file differs from a fresh generation")
    a = ap.parse_args(argv)
    definition, digest = read_definition(a.definition)
    if a.check:
        commit, stamped = a.contract_commit or read_stamp()[0], read_stamp()[1]
        if digest != stamped:
            print(f"the definition file has sha256 {digest}, GENERATED_FROM names {stamped}")
            return 1
    else:
        if not a.contract_commit:
            ap.error("--contract-commit is required to write")
        commit = a.contract_commit
    files = generate(definition, source_text(commit))
    existing = committed_generated() | {"cmake/interface_files.cmake"}
    stale = sorted(existing - set(files))
    if a.check:
        changed = sorted(p for p, t in files.items() if not (ROOT / p).exists() or without_first_line((ROOT / p).read_text()) != without_first_line(t))
        for p in changed + [f"{p} (stale)" for p in stale]:
            print("differs:", p)
        return 1 if changed or stale else 0
    out = Path(a.out_dir) if a.out_dir else ROOT
    for p in stale if out == ROOT else []:
        (out / p).unlink()
    for p, t in files.items():
        (out / p).parent.mkdir(parents=True, exist_ok=True)
        (out / p).write_text(t)
    (out / "GENERATED_FROM").write_text(stamp(commit, digest))
    print(f"wrote {len(files)} files from {STAMP_NAME} sha256 {digest[:12]} of more_vehicle_contract {commit[:8]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
