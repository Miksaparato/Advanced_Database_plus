"""成员A · 弹幕 protobuf 解析自测（无网络，手工构造二进制）。"""
from __future__ import annotations

from crawler import dm_pb


def _varint(v):
    out = b""
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out += bytes([b | 0x80])
        else:
            out += bytes([b])
            return out


def _len_field(field_no, payload):
    return _varint((field_no << 3) | 2) + _varint(len(payload)) + payload


def _elem(id_, progress_ms, content, mode):
    return (
        _varint((1 << 3) | 0) + _varint(id_)
        + _varint((2 << 3) | 0) + _varint(progress_ms)
        + _varint((3 << 3) | 0) + _varint(mode)
        + _len_field(7, content.encode("utf-8"))
    )


def test_parse_single_segment():
    msg = _len_field(1, _elem(1001, 12345, "扫地机卡毛了", 1)) + _len_field(1, _elem(1002, 60000, "避障翻车", 5))
    elems = dm_pb.parse_dm_seg(msg)
    assert len(elems) == 2
    assert elems[0]["id"] == 1001 and elems[0]["progress"] == 12345
    assert elems[0]["content"] == "扫地机卡毛了" and elems[0]["mode"] == 1
    assert elems[1]["id"] == 1002


def test_parse_empty():
    assert dm_pb.parse_dm_seg(b"") == []


def test_skip_unknown_fields():
    e = _elem(7, 1000, "x", 1) + _varint((99 << 3) | 0) + _varint(123)
    elems = dm_pb.parse_dm_seg(_len_field(1, e))
    assert elems[0]["id"] == 7 and elems[0]["content"] == "x"
