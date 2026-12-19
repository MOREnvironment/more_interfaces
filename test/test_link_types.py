"""The types of the user message over a link, of the order window and of the link transports, by name and type, as the generator writes them."""
import pytest


@pytest.fixture(scope="module")
def files(generator, definition):
    d, _ = generator.read_definition(definition)
    return generator.generate(d, "x")


def fields(text):
    """(type, name) of the fields of a generated file, in order."""
    out = []
    for line in text.splitlines():
        if line and not line.startswith("#"):
            body = line.partition("  # ")[0].split(" ")
            out.append((body[0], body[1]))
    return out


def test_the_order_is_a_message_of_its_own_and_a_member_of_the_union(files):
    assert fields(files["msg/SendLinkMessage.msg"]) == [("string", "link"), ("string", "peer"), ("uint8[]", "payload")]
    assert ("SendLinkMessage[<=1]", "send_link_message") in fields(files["msg/Order.msg"])
    names = [n for _, n in fields(files["msg/Order.msg"])]
    assert names.index("send_link_message") == names.index("rows") + 1


def test_the_link_report_carries_the_bytes_last(files):
    got = fields(files["msg/LinkReport.msg"])
    assert got[-1] == ("uint8[]", "payload")
    assert [n for _, n in got] == ["header", "stream_seq", "session_id", "t", "link", "peer", "kind", "seq", "size_bytes", "snr_db", "arrival", "rssi_db", "integrity", "payload"]


def test_the_sent_report_ends_with_the_order_id_and_the_reason(files):
    assert fields(files["msg/LinkSentReport.msg"]) == [
        ("std_msgs/Header", "header"), ("uint64", "stream_seq"), ("uint64", "session_id"), ("float64", "t"), ("string", "link"), ("string", "peer"),
        ("string", "kind"), ("int64", "seq"), ("int64", "size_bytes"), ("string", "outcome"), ("uint32", "order_id"), ("string", "reason")]


def test_the_transport_record(files):
    assert fields(files["msg/LinkTransport.msg"]) == [("string", "link"), ("string", "kind"), ("string", "peer"), ("string", "sender"),
                                                      ("float64", "period_s"), ("int64", "max_size_bytes")]


def test_the_capabilities_state_the_window_the_transports_and_the_references_just_before_the_order_id(files):
    got = fields(files["msg/CapabilitiesReport.msg"])
    assert got[-9:] == [("float64", "max_age"), ("float64", "max_future"), ("LinkTransport[]", "link_transports"), ("LinkPeer[]", "link_peers"),
                        ("ReferenceAxes[]", "references"), ("float64", "reference_timeout"), ("string", "reference_fallback"),
                        ("float64", "reference_default_speed"), ("uint32", "order_id")]


def test_the_peer_orders_are_messages_of_their_own_and_members_of_the_union(files):
    assert fields(files["msg/RequestPeerReport.msg"]) == [("string", "link"), ("string", "peer"), ("string", "mode"), ("float64", "period_s")]
    assert fields(files["msg/RangePeer.msg"]) == [("string", "link"), ("string", "peer")]
    names = [n for _, n in fields(files["msg/Order.msg"])]
    assert "range_peer" in names and "request_peer_report" in names


def test_the_range_report_ends_with_the_order_id_and_the_reason(files):
    assert fields(files["msg/RangeReport.msg"]) == [
        ("std_msgs/Header", "header"), ("uint64", "stream_seq"), ("uint64", "session_id"), ("float64", "t"), ("string", "link"), ("string", "peer"),
        ("float64", "range_m"), ("float64", "travel_time_s"), ("string", "outcome"), ("uint32", "order_id"), ("string", "reason")]


def test_the_peer_record_and_the_text_of_a_setting(files):
    assert fields(files["msg/LinkPeer.msg"]) == [("string", "link"), ("string", "peer")]
    assert ("rcl_interfaces/Parameter[]", "settings") in fields(files["msg/SetPayload.msg"])


def test_every_generated_file_is_listed_for_the_build(files):
    listing = files["cmake/interface_files.cmake"]
    for name in ("SendLinkMessage", "LinkSentReport", "LinkTransport", "RequestPeerReport", "RangePeer", "RangeReport", "LinkPeer"):
        assert f'"msg/{name}.msg"' in listing


def test_the_committed_files_are_the_generated_ones(files):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for name in ("SendLinkMessage", "LinkSentReport", "LinkTransport", "LinkReport", "CapabilitiesReport", "Order", "RequestPeerReport", "RangePeer",
                 "RangeReport", "LinkPeer"):
        path = root / "msg" / f"{name}.msg"
        assert path.exists(), f"msg/{name}.msg is not committed"
        assert path.read_text().split("\n", 1)[1] == files[f"msg/{name}.msg"].split("\n", 1)[1], f"msg/{name}.msg differs from the generated file"
