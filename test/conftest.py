"""Shared helpers: the generator module, loaded by path (it is a tool, not a package)."""
import importlib.util
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def generator():
    spec = importlib.util.spec_from_file_location("generate_interfaces", ROOT / "tools" / "generate_interfaces.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def generated_interface_paths():
    """The interface files the generator writes (the rest of msg/ is written by hand)."""
    listing = (ROOT / "cmake" / "interface_files.cmake").read_text()
    return [ROOT / m for m in re.findall(r'list\(APPEND INTERFACE_FILES "([^"]+)"\)', listing)]


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="session")
def exporter():
    pytest.importorskip("numpy")
    pytest.importorskip("more_generic_models.vehicle_api.messages")        # the exporter reads this module of the library once; without it its tests are left out
    return load_tool("export_definition")


def definition_path() -> Path:
    """The definition file: the one the environment variable ``VEHICLE_API_DEFINITION`` names, else the contract checkout beside this repository
    (``../more_vehicle_contract``). The repository keeps no copy; ``GENERATED_FROM`` says which file the committed types come from."""
    named = os.environ.get("VEHICLE_API_DEFINITION")
    path = Path(named) if named else ROOT.parent / "more_vehicle_contract" / "more_vehicle_contract" / "data" / "vehicle_api.yaml"
    if not path.exists():
        pytest.fail(f"no definition file at {path}: set VEHICLE_API_DEFINITION to data/vehicle_api.yaml of the contract commit named in GENERATED_FROM")
    return path


@pytest.fixture(scope="session")
def definition():
    return definition_path()
