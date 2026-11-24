"""Shared helpers: the generator module, loaded by path (it is a tool, not a package)."""
import importlib.util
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
