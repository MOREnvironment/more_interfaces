"""Field metadata of the library (unit, frame, doc) in the field comments, and the list of what the library states as unknown (works on any library
version: the class under test is built here, not read from the library)."""
import dataclasses
import math

import numpy as np


def _cls():
    def f(unit, frame="none", default=dataclasses.MISSING, doc="", elements=None):
        meta = {"unit": unit, "frame": frame, "doc": doc, **({"elements": elements} if elements else {})}
        return dataclasses.field(metadata=meta) if default is dataclasses.MISSING else dataclasses.field(default=default, metadata=meta)

    @dataclasses.dataclass
    class Probe:
        t: float = f("s")
        pos: np.ndarray = f("mixed", "ned", doc="[north, east (m), yaw (rad)]", elements={"kind": "vector", "length": 3, "dtype": "float"})
        speed: float = f("m/s", "unknown", 1.0, doc="over ground or through water")
        origin: float = f("m", "geodetic", 2.0)
        level: str = f("enum", default="a")
        bare: float = 0.0
    return Probe


def test_unit_frame_and_doc_go_into_the_comment_and_unknowns_are_counted(exporter):
    exporter.UNKNOWN.clear()
    gaps = exporter.Gaps()
    lines = {r["name"]: r for r in exporter.field_lines(_cls(), gaps, skip=("t",))}
    assert (lines["pos"]["unit"], lines["pos"]["frame"], lines["pos"]["text"]) == ("mixed", "ned", "[north, east (m), yaw (rad)]")
    assert lines["speed"]["unit"] == "m/s" and lines["speed"]["frame"] == "unknown" and lines["speed"]["text"] == "over ground or through water"
    assert "frame" not in lines["level"] and lines["level"]["unit"] == "enum" and "text" not in lines["level"]
    assert [g for g in gaps] == ["Probe.bare: unit and frame"] and lines["bare"]["gap"] is True
    assert sorted(exporter.UNKNOWN) == ["Probe.pos: unit mixed", "Probe.speed: frame unknown"]


def test_a_field_the_library_cannot_say_stops_the_generator(exporter):
    import pytest

    @dataclasses.dataclass
    class Bare:
        a: np.ndarray = dataclasses.field(metadata={"unit": "mixed", "frame": "none", "doc": ""})

    with pytest.raises(TypeError, match="no mapping and no `elements`"):
        exporter.field_lines(Bare, exporter.Gaps(), skip=())
