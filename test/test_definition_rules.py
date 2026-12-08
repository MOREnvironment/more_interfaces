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
            if m["role"] == "report":
                assert a["kind"].startswith("absent"), (m["name"], f["name"])
                assert not re.search(r"\[<=\d+\]$", f["type"]) or f["name"] == "covariance", (m["name"], f["name"], f["type"])
            else:
                assert a["kind"].startswith("optional") and re.search(r"\[<=\d+\]$", f["type"]), (m["name"], f["name"], f["type"])
    assert n >= 50


def test_order_reference_is_required_and_first(d):
    with_ref = [m for m in d["messages"] if m["role"] in ("order", "maneuver") and any(f["name"] == "origin_lat" for f in m["fields"])]
    assert len(with_ref) == 9, [m["name"] for m in with_ref]
    for m in with_ref:
        assert [(f["type"], f["name"]) for f in m["fields"][:2]] == [("float64", "origin_lat"), ("float64", "origin_lon")] and "default" not in m["fields"][0], m["name"]


def test_a_report_carries_the_ros_only_fields_in_its_envelope(d):
    for m in d["messages"]:
        names = [f["name"] for f in m.get("envelope", [])]
        assert (names[:3] == ["header", "stream_seq", "t"]) == (m["role"] == "report"), m["name"]
        assert not {"header", "stream_seq", "t"} & {f["name"] for f in m["fields"]} or m["role"] != "report", m["name"]


def test_no_msg_carries_a_nan_or_inf_literal():
    bad = [(p.name, ln) for p in generated_interface_paths()
           for ln in p.read_text().splitlines() if re.search(r"\b-?(nan|inf)\b", ln.split("#")[0], re.I)]
    assert not bad, bad


def test_no_names_the_interface_must_not_carry():
    banned = re.compile(r"\b(dune|imc|nmea|capnp|marie|grethe|remus|otter|ros1)\b", re.I)
    hits = [(p.name, m.group(0)) for p in generated_interface_paths()
            for m in [banned.search(p.read_text())] if m]
    assert not hits, hits
