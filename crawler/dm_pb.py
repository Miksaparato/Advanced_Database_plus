"""成员A · A2 弹幕 protobuf 解析（seg.so → DmSegMobileReply）。

手写最小 protobuf 解码器（varint + length-delimited），不引 protobuf 运行时；
只解析需要的字段，其余字段跳过，对未知字段向后兼容。
"""
from __future__ import annotations

_WIRE_VARINT = 0
_WIRE_LEN = 2


def _read_varint(buf, pos):
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("protobuf: varint 越界")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7


def _read_field(buf, pos):
    key, pos = _read_varint(buf, pos)
    field_no = key >> 3
    wire_type = key & 0x07
    if wire_type == _WIRE_VARINT:
        value, pos = _read_varint(buf, pos)
    elif wire_type == _WIRE_LEN:
        length, pos = _read_varint(buf, pos)
        if pos + length > len(buf):
            raise ValueError("protobuf: length-delimited 越界")
        value = buf[pos:pos + length]
        pos += length
    else:
        raise ValueError(f"protobuf: 不支持的 wire_type={wire_type}")
    return field_no, wire_type, value, pos


def _parse_elem(data: bytes) -> dict:
    """解析单个 DanmakuElem。progress 保留毫秒。"""
    elem = {}
    pos = 0
    while pos < len(data):
        field_no, wire_type, value, pos = _read_field(data, pos)
        if wire_type == _WIRE_LEN and field_no in (6, 7, 10, 12):
            try:
                value = value.decode("utf-8", errors="replace")
            except Exception:
                value = ""
        if field_no == 1:
            elem["id"] = value
        elif field_no == 2:
            elem["progress"] = value
        elif field_no == 3:
            elem["mode"] = value
        elif field_no == 4:
            elem["fontsize"] = value
        elif field_no == 5:
            elem["color"] = value
        elif field_no == 6:
            elem["midHash"] = value
        elif field_no == 7:
            elem["content"] = value
        elif field_no == 8:
            elem["ctime"] = value
        elif field_no == 9:
            elem["weight"] = value
        elif field_no == 10:
            elem["action"] = value
        elif field_no == 11:
            elem["pool"] = value
        elif field_no == 12:
            elem["idStr"] = value
    return elem


def parse_dm_seg(data: bytes):
    """解析整个 DmSegMobileReply，返回 DanmakuElem dict 列表。"""
    elems = []
    pos = 0
    while pos < len(data):
        field_no, wire_type, value, pos = _read_field(data, pos)
        if field_no == 1 and wire_type == _WIRE_LEN:
            elems.append(_parse_elem(value))
    return elems
