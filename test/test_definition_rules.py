"""Rules of the definition file that the generated types rely on: absence in an order and in a report, the order reference first, no non-finite literal."""
import re

import pytest
from conftest import generated_interface_paths


@pytest.fixture(scope="module")
def d(generator, definition):
    return generator.read_definition(definition)[0]


def test_an_optional_field_is_a_bounded_array_that_says_what_empty_means(d):
    n = 0
    for m in d["messages"]:
        for f in m["fields"]:
            a = f.get("absence")
            if not a:
                continue
            n += 1
            assert a["meaning"] and (a["kind"] == "absent_array" or a["library_default"]), (m["name"], f["name"])
            assert "default" not in f, (m["name"], f["name"])
            if "report" in m["roles"] or m["roles"] == ["record"] or (m["name"] == "SetLimits" and f["name"] in ("origin_lat", "origin_lon")):
                assert a["kind"].startswith("absent"), (m["name"], f["name"])
                assert not re.search(r"\[<=\d+\]$", f["type"]) or f["name"] == "covariance", (m["name"], f["name"], f["type"])
            else:
                assert a["kind"].startswith("optional") and re.search(r"\[<=\d+\]$", f["type"]), (m["name"], f["name"], f["type"])
    assert n >= 50


def test_order_reference_is_required_and_first(d):
    with_ref = [m for m in d["messages"] if set(m["roles"]) & {"order", "maneuver"} and any(f["name"] == "origin_lat" for f in m["fields"])]
    assert len(with_ref) == 10, [m["name"] for m in with_ref]
    for m in (m for m in with_ref if m["name"] != "SetLimits"):       # its origin is the one absent pair of an order and comes after the region
        assert [(f["type"], f["name"]) for f in m["fields"][:2]] == [("float64", "origin_lat"), ("float64", "origin_lon")] and "default" not in m["fields"][0], m["name"]


def test_a_report_starts_with_its_t_and_keeps_only_ros_side_fields_in_the_envelope(d):
    reports = [m for m in d["messages"] if "report" in m["roles"]]
    assert len(reports) == 31          # 30 of 1.0.0 and PeerAbortReport of 1.1.0
    for m in reports:
        assert m["fields"][0]["name"] == "t" and m["fields"][0].get("required"), m["name"]
        names = [f["name"] for f in m.get("envelope", [])]
        assert names[:3] == ["header", "stream_seq", "session_id"] and set(names) - {"header", "stream_seq", "session_id", "child_frame_id", "end_at_reply"} == set(), m["name"]
        assert "t" not in names, m["name"]
    assert [f.get("after") for f in next(m for m in reports if m["name"] == "EstimatedStateReport")["envelope"]] == [None, None, None, "t"]
    assert all(not m.get("envelope") for m in d["messages"] if "report" not in m["roles"])


def test_required_roles_and_entry_sources_are_stated(d):
    required = [f for m in d["messages"] for f in m["fields"] if f.get("required")]
    assert len(required) >= 139 and all("default" not in f and "absence" not in f for f in required)
    assert next(m for m in d["messages"] if m["name"] == "Brake")["roles"] == ["order", "maneuver"]
    entries = [m for m in d["messages"] if m["roles"] == ["entry"]]
    assert len(entries) == 5 and all(m["from_tuple_of"] for m in entries)
    for m in d["messages"]:
        if m["roles"] != ["entry"]:
            assert "from_tuple_of" not in m, m["name"]


def test_absence_carries_the_librarys_own_word_and_numbers(d):
    kinds = {}
    for m in d["messages"]:
        for f in m["fields"]:
            a = f.get("absence")
            if a:
                kinds.setdefault(a["kind"], []).append(a)
                v = a.get("library_default")
                assert v is None or isinstance(v, (float, list)), (m["name"], f["name"], v)
    assert sum("when_unset" not in a for xs in kinds.values() for a in xs) == 5
    assert all(a["when_unset"] in ("unchanged", "unbounded", "not_given", "not_available") for xs in kinds.values() for a in xs if "when_unset" in a)


def test_no_msg_carries_a_nan_or_inf_literal():
    bad = [(p.name, ln) for p in generated_interface_paths()
           for ln in p.read_text().splitlines() if re.search(r"\b-?(nan|inf)\b", ln.split("#")[0], re.I)]
    assert not bad, bad


def test_no_names_the_interface_must_not_carry():
    banned = re.compile(r"\b(dune|imc|nmea|capnp|marie|grethe|remus|otter|ros1)\b", re.I)
    hits = [(p.name, m.group(0)) for p in generated_interface_paths()
            for m in [banned.search(p.read_text())] if m]
    assert not hits, hits
