#!/usr/bin/env python3
"""Record the type hashes of an installed build of this package, or check a build against the recorded file.

ROS does not connect two ends whose type hashes differ, so the hashes are the contract between a client and a server. The build writes one type description
file per interface under ``share/more_interfaces/{msg,srv,action}/``; each lists the hash of its own type and of the types it is made of. This tool reads those
files, keeps the hashes of the types of this package (every name that starts with ``more_interfaces/``), and writes them sorted into ``type_hashes.yaml``.

    python tools/record_type_hashes.py [--share DIR] [--out type_hashes.yaml]            write the file from the build (refused when the build lacks a generated type)
    python tools/record_type_hashes.py [--share DIR] [--out type_hashes.yaml] --check    write nothing; exit 1 and name every difference

``--share`` is the folder ``share/more_interfaces`` of the install (default: the one found through ``AMENT_PREFIX_PATH``). The hashes of the types of other
packages (``builtin_interfaces``, ``std_msgs``, ...) are not recorded: they belong to those packages and may differ between distributions.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

PACKAGE = "more_interfaces"
ROOT = Path(__file__).resolve().parent.parent
HEADER = ("# The type hashes of the types of more_interfaces, from the type description files of a build (share/more_interfaces/{msg,srv,action}/*.json).\n"
          "# Written by tools/record_type_hashes.py; `--check` fails when a build differs. The same file holds on every distribution that is supported.\n")


def find_share() -> Path:
    for prefix in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep):
        if prefix and (Path(prefix) / "share" / PACKAGE).is_dir():
            return Path(prefix) / "share" / PACKAGE
    raise SystemExit("no installed more_interfaces found: pass --share <install>/share/more_interfaces")


def collect(share: Path) -> dict:
    """{type name: hash} of the types of this package named in the description files under ``share``. A name with two different hashes is an error."""
    found = {}
    for path in sorted(Path(share).glob("*/*.json")):
        for entry in json.loads(path.read_text()).get("type_hashes", []):
            name, digest = entry["type_name"], entry["hash_string"]
            if not name.startswith(PACKAGE + "/"):
                continue
            if found.setdefault(name, digest) != digest:
                raise SystemExit(f"{name} has two hashes in the build ({path.name})")
    return found


def expected(listing: Path) -> set:
    """The type names of the generated files listed in ``cmake/interface_files.cmake``: ``msg/Abort.msg`` is ``more_interfaces/msg/Abort``."""
    return {f"{PACKAGE}/{p.split('/')[0]}/{p.split('/')[1].rsplit('.', 1)[0]}" for p in re.findall(r'list\(APPEND INTERFACE_FILES "([^"]+)"\)', Path(listing).read_text())}


def dump(hashes: dict) -> str:
    return HEADER + "types:\n" + "".join(f"  {name}: {hashes[name]}\n" for name in sorted(hashes))


def read(path: Path) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        if line.startswith("  ") and ": " in line:
            name, digest = line.strip().split(": ")
            out[name] = digest
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--share", type=Path, help="share/more_interfaces of the install (default: through AMENT_PREFIX_PATH)")
    ap.add_argument("--out", type=Path, default=ROOT / "type_hashes.yaml", help="the file to write or, with --check, to compare with")
    ap.add_argument("--listing", type=Path, default=ROOT / "cmake" / "interface_files.cmake", help="the list of generated files the build must hold before the file is written")
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 when the build differs from the file")
    a = ap.parse_args(argv)
    built = collect(a.share or find_share())
    if not built:
        print("the build has no types of", PACKAGE)
        return 1
    if not a.check:
        missing = sorted(expected(a.listing) - set(built))
        if missing:
            print("the build is partial; the file is not written. Not in the build:\n" + "\n".join(missing))
            return 1
        a.out.write_text(dump(built))
        print(f"wrote {len(built)} type hashes to {a.out}")
        return 0
    if not a.out.exists():
        print(f"no recorded file at {a.out}")
        return 1
    recorded = read(a.out)
    lines = [f"changed: {n} recorded {recorded[n]} built {built[n]}" for n in sorted(set(built) & set(recorded)) if built[n] != recorded[n]]
    lines += [f"not in the build: {n}" for n in sorted(set(recorded) - set(built))] + [f"not recorded: {n}" for n in sorted(set(built) - set(recorded))]
    print("\n".join(lines) if lines else f"{len(built)} type hashes equal the recorded ones")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
