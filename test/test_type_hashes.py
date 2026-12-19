"""tools/record_type_hashes.py writes the type hashes of an installed build and checks a build against the recorded file."""
import json

import pytest

from conftest import load_tool


@pytest.fixture(scope="module")
def tool():
    return load_tool("record_type_hashes")


def _install(root, entries):
    """A fake install: share/more_interfaces/<kind>/<Name>.json with the hashes the file names."""
    for kind, name, hashes in entries:
        path = root / "share" / "more_interfaces" / kind / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"type_description_msg": {}, "type_hashes": [{"type_name": t, "hash_string": h} for t, h in hashes]}))
    return root / "share" / "more_interfaces"


LISTING = ('list(APPEND INTERFACE_FILES "msg/Abort.msg")\nlist(APPEND INTERFACE_FILES "srv/Claim.srv")\n')
ENTRIES = [("msg", "Abort", [("more_interfaces/msg/Abort", "RIHS01_aa")]),
           ("srv", "Claim", [("more_interfaces/srv/Claim", "RIHS01_bb"), ("more_interfaces/srv/Claim_Request", "RIHS01_cc"), ("builtin_interfaces/msg/Time", "RIHS01_tt")])]


def _listing(tmp_path, text=LISTING):
    p = tmp_path / "interface_files.cmake"
    p.write_text(text)
    return str(p)


def test_the_file_lists_each_type_of_the_package_once_sorted(tool, tmp_path):
    share = _install(tmp_path / "a", ENTRIES)
    assert tool.collect(share) == {"more_interfaces/msg/Abort": "RIHS01_aa", "more_interfaces/srv/Claim": "RIHS01_bb", "more_interfaces/srv/Claim_Request": "RIHS01_cc"}
    out = tmp_path / "type_hashes.yaml"
    assert tool.main(["--share", str(share), "--out", str(out), "--listing", _listing(tmp_path)]) == 0
    text = out.read_text()
    assert text.index("Abort") < text.index("Claim:") < text.index("Claim_Request")


def test_check_passes_on_the_same_hashes_and_names_the_difference(tool, tmp_path, capsys):
    share = _install(tmp_path / "a", ENTRIES)
    out = tmp_path / "type_hashes.yaml"
    tool.main(["--share", str(share), "--out", str(out), "--listing", _listing(tmp_path)])
    assert tool.main(["--share", str(share), "--out", str(out), "--check"]) == 0
    other = _install(tmp_path / "b", [("msg", "Abort", [("more_interfaces/msg/Abort", "RIHS01_zz")]), ENTRIES[1]])
    assert tool.main(["--share", str(other), "--out", str(out), "--check"]) == 1
    assert "more_interfaces/msg/Abort" in capsys.readouterr().out
    fewer = _install(tmp_path / "c", ENTRIES[1:])
    assert tool.main(["--share", str(fewer), "--out", str(out), "--check"]) == 1


def test_record_refuses_a_partial_build_and_names_what_is_missing(tool, tmp_path, capsys):
    share = _install(tmp_path / "a", ENTRIES[:1])
    out = tmp_path / "type_hashes.yaml"
    assert tool.main(["--share", str(share), "--out", str(out), "--listing", _listing(tmp_path)]) == 1
    assert "more_interfaces/srv/Claim" in capsys.readouterr().out and not out.exists()


def test_check_does_not_write(tool, tmp_path):
    share = _install(tmp_path / "a", ENTRIES)
    out = tmp_path / "type_hashes.yaml"
    assert tool.main(["--share", str(share), "--out", str(out), "--check"]) == 1 and not out.exists()


def test_the_recorded_hashes_are_the_ones_of_this_build(tool, capsys):
    """A type changed without recording its hash again fails the build: the build's own share folder is checked against ``type_hashes.yaml``."""
    from pathlib import Path
    ament = pytest.importorskip("ament_index_python.packages")
    try:
        share = Path(ament.get_package_share_directory("more_interfaces"))
    except ament.PackageNotFoundError:
        pytest.skip("more_interfaces is not installed")
    assert tool.main(["--share", str(share), "--check"]) == 0, capsys.readouterr().out
