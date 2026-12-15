import json

import pytest

from tkstudio_runtime.protocol import MAX_LINE_BYTES, PROTOCOL_VERSION, LineBuffer, ProtocolError, decode, encode


def test_roundtrip():
    line = encode("wire.pick", 3, uid="01JF3X", widget_type="ttk.Button", shift=False)
    assert line.endswith(b"\n") and line.count(b"\n") == 1
    msg = decode(line)
    assert msg == {
        "v": PROTOCOL_VERSION,
        "type": "wire.pick",
        "id": 3,
        "uid": "01JF3X",
        "widget_type": "ttk.Button",
        "shift": False,
    }


def test_unicode_and_newlines_in_payload():
    msg = decode(encode("log", 1, level="info", text="a\nb ✓"))
    assert msg["text"] == "a\nb ✓"


@pytest.mark.parametrize(
    "line",
    [
        b"not json",
        b"[1,2]",
        json.dumps({"v": 2, "type": "shutdown", "id": 1}).encode(),
        json.dumps({"v": 1, "type": "nope", "id": 1}).encode(),
        json.dumps({"v": 1, "type": "shutdown", "id": True}).encode(),
        json.dumps({"v": 1, "type": "select", "id": 1}).encode(),
        b"\xff\xfe",
    ],
)
def test_decode_rejects(line):
    with pytest.raises(ProtocolError):
        decode(line)


def test_encode_validation():
    with pytest.raises(ProtocolError):
        encode("select", 1)
    with pytest.raises(ProtocolError):
        encode("bogus", 1)
    with pytest.raises(ProtocolError):
        encode("shutdown", 1, type="x")
    with pytest.raises(ProtocolError):
        encode("log", 1, level="info", text="x" * MAX_LINE_BYTES)


def test_unknown_fields_ignored():
    raw = json.dumps({"v": 1, "type": "shutdown", "id": 9, "future": 1}).encode()
    assert decode(raw)["future"] == 1


def test_line_buffer_splits_and_limits():
    buf = LineBuffer()
    a = encode("shutdown", 1)
    b = encode("select", 2, uid="u")
    data = a + b
    assert buf.feed(data[:5]) == []
    lines = buf.feed(data[5:])
    assert [decode(x)["id"] for x in lines] == [1, 2]
    with pytest.raises(ProtocolError):
        buf.feed(b"x" * (MAX_LINE_BYTES + 1))
