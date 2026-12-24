"""The fields, records, services and codes added to the definition file are in the generated types, by name and type."""
import re

import pytest

CODES = ("unknown_order", "not_taken_by_vehicle", "invalid_field", "not_implemented", "not_stored", "state", "not_armed", "expired", "no_reply", "not_owner")
ECHO_REPORTS = ("AbortReport", "LimitsReport", "CapabilitiesReport", "PartStateReport", "PayloadStateReport")


@pytest.fixture(scope="module")
def files(generator, definition):
    d, _ = generator.read_definition(definition)
    return generator.generate(d, "x"), d


def sections(text):
    """The parts of a generated file separated by `---`, each a list of (type, name, default, note)."""
    out, cur = [], []
    for line in text.splitlines():
        if line.startswith("---"):
            out.append(cur)
            cur = []
        elif line and not line.startswith("#"):
            body, _, note = line.partition("  # ")
            parts = body.split(" ", 2)
            cur.append((parts[0], parts[1], parts[2] if len(parts) > 2 else None, note))
    out.append(cur)
    return out


def typed(fields):
    return [(t, n) for t, n, _, _ in fields]


def test_order_validity_is_a_record_with_a_stamp_and_a_window(files):
    f, d = files
    assert typed(sections(f["msg/OrderValidity.msg"])[0]) == [("float64", "stamp"), ("float64", "valid_for")]
    m = next(m for m in d["messages"] if m["name"] == "OrderValidity")
    assert m["roles"] == ["record"]
    stamp, window = m["fields"]
    for x in (stamp, window):
        assert x.get("required") and "absence" not in x and "default" not in x, x["name"]
        assert "refused" in x["text"] and "default-built" in x["text"]
    assert "NaN" in stamp["text"] and "above 0" in window["text"] and "invalid_field" in window["text"]
    assert "absent:" not in f["msg/OrderValidity.msg"]
    for word in ("no stamp", "maximum age", "even when ``valid_for`` is infinite", "exempt from all of it and never held", "in the future", "stamp 0, valid_for 0"):
        assert word in m["doc"], word


def test_the_order_services_carry_the_validity_and_the_session(files):
    f, _ = files
    send, validate = (sections(f[f"srv/{n}.srv"]) for n in ("SendOrder", "ValidateOrder"))
    assert typed(send[0]) == [("Order", "order"), ("OrderValidity", "validity"), ("string", "token")]
    assert typed(validate[0]) == [("Order", "order"), ("OrderValidity", "validity"), ("string", "token")]
    assert typed(send[1]) == [("uint32", "order_id"), ("string", "error"), ("string", "code"), ("uint64", "session_id")]
    assert typed(validate[1]) == [("uint32", "order_id"), ("string", "error"), ("string", "code"), ("uint64", "session_id")]
    for n in ("SendOrder", "ValidateOrder"):
        assert "wall clock of the sender" in f[f"srv/{n}.srv"], "the request says which clock the stamp is on"
        assert "a request built with default values (stamp 0, valid_for 0) is refused with invalid_field; set valid_for to a duration or to infinity" in f[f"srv/{n}.srv"]
        assert "except Abort and the order kinds the contract's rows list as needing no claim" in f[f"srv/{n}.srv"]
        assert "never refused for its stamp or window, and never held" in f[f"srv/{n}.srv"]
    assert "empty: no token, and the order is refused with code not_owner" in f["srv/SendOrder.srv"]
    assert "the order needs the claim like SendOrder: an empty token, another token or no holder is refused with code not_owner" in f["srv/ValidateOrder.srv"]
    assert "stamp" not in [x[1] for x in sections(f["srv/ValidateOrder.srv"])[0]], "the validity is the record, not a Time and a Duration"


def test_describe_says_what_the_backend_is_and_who_holds_it(files):
    f, _ = files
    resp = typed(sections(f["srv/Describe.srv"])[1])
    assert resp == [("string", "vehicle"), ("string", "model"), ("string", "contract_version"), ("string", "backend"), ("string", "backend_id"),
                    ("uint64", "session_id"), ("string", "clock"), ("string", "frame_prefix"), ("string", "frame_mode"), ("float64", "lease_timeout_s"),
                    ("float64", "stop_timeout_s"), ("diagnostic_msgs/KeyValue[]", "more")]
    assert "api/status" in f["srv/Describe.srv"], "the live state of the claim is a latched row, not a field"


def test_the_session_message_and_the_lease_services(files):
    f, _ = files
    assert typed(sections(f["msg/Session.msg"])[0]) == [("uint64", "session_id"), ("builtin_interfaces/Time", "stamp")]
    claim, renew, release = (sections(f[f"srv/{n}.srv"]) for n in ("Claim", "Renew", "Release"))
    assert typed(claim[0]) == [("string", "client"), ("bool", "force"), ("string", "token"), ("float64", "stamp")]
    assert typed(claim[1]) == [("bool", "granted"), ("string", "token"), ("uint64", "generation"), ("string", "owner"), ("string", "code"), ("string", "error"),
                               ("string", "lease_state"), ("float64", "server_time")]
    assert typed(renew[0]) == [("string", "token"), ("float64", "stamp")]
    assert typed(renew[1]) == [("bool", "held"), ("float64", "remaining_s"), ("string", "code"), ("string", "error"), ("float64", "server_time")]
    assert "not_owner" in f["srv/Renew.srv"]
    for word in ("stopping", "wait and retry", "stop_failed", "force"):
        assert word in f["srv/Claim.srv"], word
    assert typed(release[0]) == [("string", "token"), ("bool", "leave_running")]
    assert typed(release[1]) == [("bool", "released"), ("string", "code"), ("string", "error")]


def test_every_report_has_its_session_right_after_the_stream_sequence(files):
    f, d = files
    reports = [m["name"] for m in d["messages"] if "report" in m["roles"]]
    assert len(reports) == 31          # 30 of 1.0.0 and PeerAbortReport of 1.1.0
    for name in reports:
        names = [n for _, n, _, _ in sections(f[f"msg/{name}.msg"])[0]]
        i = names.index("stream_seq")
        assert names[i + 1] == "session_id", name
        assert typed(sections(f[f"msg/{name}.msg"])[0])[i + 1] == ("uint64", "session_id")


def test_the_reports_that_answer_an_order_by_echo_carry_its_id_as_a_normal_field(files):
    f, d = files
    for name in ECHO_REPORTS:
        m = next(m for m in d["messages"] if m["name"] == name)
        assert m["fields"][-1]["name"] == "order_id" and m["fields"][-1]["type"] == "uint32", name
        assert "order_id" not in [e["name"] for e in m["envelope"]], name
        assert "0" in m["fields"][-1]["text"] and "not given" in m["fields"][-1]["text"]
        assert ("uint32", "order_id") in typed(sections(f[f"msg/{name}.msg"])[0])


def test_the_library_fields_of_the_proposals(files):
    f, _ = files
    cap = typed(sections(f["msg/CapabilitiesReport.msg"])[0])
    assert cap[-10:] == [("string[]", "not_modelled"), ("float64", "max_age"), ("float64", "max_future"), ("LinkTransport[]", "link_transports"),
                         ("LinkPeer[]", "link_peers"), ("ReferenceAxes[]", "references"), ("float64", "reference_timeout"),
                         ("string", "reference_fallback"), ("float64", "reference_default_speed"), ("uint32", "order_id")]
    part = typed(sections(f["msg/PartStateReport.msg"])[0])
    i = part.index(("float64", "value"))
    assert part[i:i + 3] == [("float64", "value"), ("float64", "bound"), ("string", "unit")]
    assert ("float64[9]", "covariance") in typed(sections(f["msg/SensorReadingReport.msg"])[0])
    assert "breach_kinds" not in f["msg/PartStateReport.msg"]
    assert "actuation_saturation" in f["msg/PartStateReport.msg"] and "roll, pitch, yaw" in f["msg/SensorReadingReport.msg"]


def test_the_closed_set_of_refusal_codes_is_named_where_a_code_is_given(files):
    f, _ = files
    for path in ("msg/OrderReply.msg", "srv/SendOrder.srv", "srv/ValidateOrder.srv", "srv/Claim.srv", "srv/Release.srv"):
        for code in CODES:
            assert code in f[path], (path, code)


def test_generated_comments_use_the_neutral_words(files):
    f, _ = files
    for path, text in f.items():
        for old in ("scenario origin", "scenario clock", "MGM default", "the library's"):
            assert old not in text, (path, old)
    assert "reference of the message" in f["msg/Abort.msg"] and "clock of the backend" in f["msg/Abort.msg"]
    assert re.search(r"\bdefault \S+", f["msg/Brake.msg"]) and "the contract's" in f["srv/SendOrder.srv"]


def test_every_order_manoeuvre_and_report_field_says_what_it_is(files):
    _, d = files
    bare = [(m["name"], x["name"]) for m in d["messages"] if set(m["roles"]) & {"order", "maneuver", "report"} for x in m["fields"] if not x.get("text")]
    assert not bare, bare
    for m in d["messages"]:
        for x in m["fields"] + m.get("envelope", []):
            assert "\n" not in x.get("text", "") and x.get("text", "").strip() == x.get("text", "")


def test_the_capabilities_report_names_the_order_kinds_that_end_at_the_reply_in_its_envelope(files):
    f, d = files
    m = next(m for m in d["messages"] if m["name"] == "CapabilitiesReport")
    assert [e["name"] for e in m["envelope"]] == ["header", "stream_seq", "session_id", "end_at_reply"]
    names = typed(sections(f["msg/CapabilitiesReport.msg"])[0])
    assert names[:5] == [("std_msgs/Header", "header"), ("uint64", "stream_seq"), ("uint64", "session_id"), ("string[]", "end_at_reply"), ("float64", "t")]


def test_texts_of_the_fix_round(files):
    f, _ = files
    for n in ("FollowPath", "GoToPoint", "Loiter", "Rows", "SpiralProfile", "StationKeeping", "SurfaceAndHold"):
        assert "height_above_ellipsoid" in f[f"msg/{n}.msg"] and "none" in f[f"msg/{n}.msg"], n
    for n in ("HoldSetpoint", "YoYo"):
        assert "depth only" in f[f"msg/{n}.msg"], n
    assert f["msg/PlanStateReport.msg"].count("inf: no bound; NaN: not known") == 2
    assert "the plan fails when the manoeuvre has run that long" in f["msg/Brake.msg"]
    assert "refused without use_current_position" in f["msg/SpiralProfile.msg"]
    assert "modelled vehicle takes commands" in f["msg/CapabilitiesReport.msg"]
    assert "0 when finished, NaN with no speed" in f["msg/PathTrackingReport.msg"]
    for w in ("lease_takeover", "lease_lapse", "stop_failed"):
        assert w in f["msg/EventReport.msg"]
    for path, text in f.items():
        assert "the scenario states" not in text and "library tuple" not in text, path


def test_second_round_texts(files):
    f, _ = files
    ev = f["msg/EventReport.msg"]
    doc = ev.split("string level")[0]
    for w in ("order_refused", "health_changed", "abort", "plan_state", "lease_takeover", "lease_lapse", "stop_failed"):
        assert w in doc, w
    assert "issued by the server" in doc and "lease_rotated" in doc and "vehicle_restarted" in doc
    assert "empty: every kind ends at its echo report" in f["msg/CapabilitiesReport.msg"]
    sp = f["msg/SpiralProfile.msg"].split("float64 ")[0]
    assert "height_above_ellipsoid" in sp and "``start_z`` empty" in sp and "NaN" not in sp
    sk = f["msg/StationKeeping.msg"].split("float64 ")[0]
    assert "NaN" not in sk and "empty" in sk


REMOVED = ("ExecutePlan", "CheckOrder", "KeyValue", "NameValue", "CalibrateIMU", "AcousticLinkEvent", "AllocatorResponse", "ConsumerLatency", "FinsResponse", "IMU",
           "QuaternionNed", "RuntimeStats", "ThrusterResponse", "BridgeLinkStatus", "CommandRefused", "FleetRegistry", "FleetSystem")


def test_the_removed_types_are_gone_from_the_package_and_the_hash_table():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    on_disk = {p.stem for kind in ("msg", "srv", "action") for p in (root / kind).glob("*.*")}
    recorded = {line.split(":")[0].strip().rsplit("/", 1)[1] for line in (root / "type_hashes.yaml").read_text().splitlines() if line.startswith("  more_interfaces/")}
    listed = (root / "CMakeLists.txt").read_text() + (root / "cmake" / "interface_files.cmake").read_text()
    for name in REMOVED:
        assert name not in on_disk, f"{name} is still a file of the package"
        assert name not in recorded, f"{name} still has a recorded hash"
        assert f"/{name}." not in listed, f"{name} is still listed for the build"


def test_order_and_maneuver_end_with_the_extension_slot(files):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for name in ("Order", "Maneuver"):
        for fields in (typed(sections(files[0][f"msg/{name}.msg"])[0]), typed(sections((root / "msg" / f"{name}.msg").read_text())[0])):
            assert fields[-1] == ("Extension[<=1]", "extension"), name
            assert ("Extension[<=1]", "extension") not in fields[:-1]


def test_the_four_mapping_fields_have_the_standard_parameter_type(files):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    d = files[1]
    mapped = sorted((m["name"], f["name"]) for m in d["messages"] for f in m["fields"] if f.get("mapping") == "parameter")
    assert mapped == [("PartAction", "settings"), ("PayloadStateReport", "settings"), ("SensorReadingReport", "values"), ("SetPayload", "settings")]
    for name, field in mapped:
        for text in (files[0][f"msg/{name}.msg"], (root / "msg" / f"{name}.msg").read_text()):
            assert ("rcl_interfaces/Parameter[]", field) in typed(sections(text)[0]), f"{name}.{field}"


def test_the_abort_to_a_peer_and_its_report_are_types_of_their_own_and_the_order_union_keeps_its_members(files):
    f, d = files
    assert typed(sections(f["msg/AbortPeer.msg"])[0]) == [("string", "link"), ("string", "peer"), ("string", "reason")]
    assert typed(sections(f["msg/PeerAbortReport.msg"])[0]) == [
        ("std_msgs/Header", "header"), ("uint64", "stream_seq"), ("uint64", "session_id"), ("float64", "t"), ("string", "link"), ("string", "peer"),
        ("string", "outcome"), ("bool", "final"), ("uint32", "order_id"), ("string", "reason")]
    order = typed(sections(f["msg/Order.msg"])[0])
    assert ("AbortPeer[<=1]", "abort_peer") not in order and order[-1] == ("Extension[<=1]", "extension"), "a kind of a minor travels in the spare place"
    assert next(u for u in d["unions"] if u["name"] == "Order")["extension_members"] == ["AbortPeer"]
    text = f["msg/PeerAbortReport.msg"]
    for word in ("in_progress", "sent", "delivered", "timeout", "error", "unsupported", "nothing more"):
        assert word in text, word
