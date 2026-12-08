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
    assert stamp["absence"]["when_unset"] == "not_given" and "default" not in stamp, "a NaN default cannot be written in a .msg"
    assert window["absence"]["when_unset"] == "unbounded" and "default" not in window
    assert "NaN" in stamp["absence"]["meaning"] or "NaN" in stamp["text"]
    assert "0" in window["text"] and "below 0" in window["text"]


def test_the_order_services_carry_the_validity_and_the_session(files):
    f, _ = files
    send, check, validate = (sections(f[f"srv/{n}.srv"]) for n in ("SendOrder", "CheckOrder", "ValidateOrder"))
    assert typed(send[0]) == [("Order", "order"), ("OrderValidity", "validity"), ("uint64", "token")]
    assert typed(check[0]) == [("Order", "order"), ("OrderValidity", "validity")]
    assert typed(validate[0]) == [("Order", "order"), ("OrderValidity", "validity"), ("uint64", "token")]
    assert typed(send[1]) == [("uint32", "order_id"), ("string", "error"), ("string", "code"), ("uint64", "session_id")]
    assert typed(check[1]) == [("bool", "takes"), ("string", "reason"), ("string", "code"), ("uint64", "session_id")]
    assert typed(validate[1]) == [("uint32", "order_id"), ("string", "error"), ("string", "code"), ("uint64", "session_id")]
    for n in ("SendOrder", "CheckOrder", "ValidateOrder"):
        assert "Describe.clock" in f[f"srv/{n}.srv"], "the request says which clock the stamp is on"
        assert "stamp" not in [x[1] for x in sections(f[f"srv/{n}.srv"])[0]], "the validity is the record, not a Time and a Duration"


def test_describe_says_what_the_backend_is_and_who_holds_it(files):
    f, _ = files
    resp = typed(sections(f["srv/Describe.srv"])[1])
    assert resp[-9:] == [("string", "contract_version"), ("string", "backend"), ("string", "backend_id"), ("uint64", "session_id"), ("string", "clock"),
                         ("string", "frame_prefix"), ("bool", "armed"), ("string", "owner"), ("float64", "lease_timeout_s")]
    assert resp[:6] == [("string", "vehicle"), ("string", "model"), ("string[]", "topics"), ("string[]", "report_topics"), ("bool", "has_capabilities"),
                        ("CapabilitiesReport", "capabilities")]


def test_the_session_message_and_the_lease_services(files):
    f, _ = files
    assert typed(sections(f["msg/Session.msg"])[0]) == [("uint64", "session_id"), ("builtin_interfaces/Time", "stamp")]
    claim, renew, release = (sections(f[f"srv/{n}.srv"]) for n in ("Claim", "Renew", "Release"))
    assert typed(claim[0]) == [("string", "client"), ("bool", "force")]
    assert typed(claim[1]) == [("bool", "granted"), ("uint64", "token"), ("uint64", "generation"), ("string", "owner"), ("string", "code"), ("string", "error")]
    assert typed(renew[0]) == [("uint64", "token")]
    assert typed(renew[1]) == [("bool", "held"), ("float64", "remaining_s")]
    assert typed(release[0]) == [("uint64", "token")]
    assert typed(release[1]) == [("bool", "released"), ("string", "code"), ("string", "error")]


def test_every_report_has_its_session_right_after_the_stream_sequence(files):
    f, d = files
    reports = [m["name"] for m in d["messages"] if "report" in m["roles"]]
    assert len(reports) == 25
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
    assert cap[-2:] == [("string[]", "not_modelled"), ("uint32", "order_id")]
    part = typed(sections(f["msg/PartStateReport.msg"])[0])
    i = part.index(("float64", "value"))
    assert part[i:i + 3] == [("float64", "value"), ("float64", "bound"), ("string", "unit")]
    assert ("float64[9]", "covariance") in typed(sections(f["msg/SensorReadingReport.msg"])[0])
    assert "breach_kinds" not in f["msg/PartStateReport.msg"]
    assert "actuation_saturation" in f["msg/PartStateReport.msg"] and "roll, pitch, yaw" in f["msg/SensorReadingReport.msg"]


def test_the_closed_set_of_refusal_codes_is_named_where_a_code_is_given(files):
    f, _ = files
    for path in ("msg/OrderReply.msg", "srv/SendOrder.srv", "srv/CheckOrder.srv", "srv/ValidateOrder.srv", "srv/Claim.srv", "srv/Release.srv"):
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
