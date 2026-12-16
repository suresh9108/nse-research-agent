"""Minimal protobuf codec for Upstox Market Data Feed V3.

Decodes FeedResponse well enough to extract LTPC ticks. Unknown fields are
skipped. This is market-data only. No order messages.
"""

from __future__ import annotations

import struct
from typing import Any


WIRE_VARINT = 0
WIRE_64BIT = 1
WIRE_LEN = 2
WIRE_32BIT = 5

TYPE_INITIAL = 0
TYPE_LIVE = 1
TYPE_MARKET_INFO = 2


class ProtoError(ValueError):
    pass


def _read_varint(buf: bytes, index: int) -> tuple[int, int]:
    shift = 0
    value = 0
    while True:
        if index >= len(buf):
            raise ProtoError("truncated varint")
        byte = buf[index]
        index += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, index
        shift += 7
        if shift > 63:
            raise ProtoError("varint too long")


def _skip(buf: bytes, index: int, wire: int) -> int:
    if wire == WIRE_VARINT:
        _, index = _read_varint(buf, index)
        return index
    if wire == WIRE_64BIT:
        return index + 8
    if wire == WIRE_LEN:
        length, index = _read_varint(buf, index)
        return index + length
    if wire == WIRE_32BIT:
        return index + 4
    raise ProtoError(f"unknown wire type {wire}")


def _iter_fields(buf: bytes):
    index = 0
    while index < len(buf):
        key, index = _read_varint(buf, index)
        field = key >> 3
        wire = key & 0x07
        start = index
        if wire == WIRE_VARINT:
            value, index = _read_varint(buf, index)
            yield field, wire, value
        elif wire == WIRE_64BIT:
            if index + 8 > len(buf):
                raise ProtoError("truncated 64-bit field")
            yield field, wire, buf[index : index + 8]
            index += 8
        elif wire == WIRE_LEN:
            length, index = _read_varint(buf, index)
            end = index + length
            if end > len(buf):
                raise ProtoError("truncated length-delimited field")
            yield field, wire, buf[index:end]
            index = end
        elif wire == WIRE_32BIT:
            if index + 4 > len(buf):
                raise ProtoError("truncated 32-bit field")
            yield field, wire, buf[index : index + 4]
            index += 4
        else:
            index = _skip(buf, start, wire)


def _as_double(raw: bytes) -> float:
    return struct.unpack("<d", raw)[0]


def _as_signed_varint(value: int) -> int:
    if value >= 1 << 63:
        return value - (1 << 64)
    return value


def decode_ltpc(buf: bytes) -> dict[str, Any]:
    tick = {"ltp": None, "ltt": None, "ltq": None, "cp": None}
    for field, wire, value in _iter_fields(buf):
        if field == 1 and wire == WIRE_64BIT:
            tick["ltp"] = _as_double(value)
        elif field == 2 and wire == WIRE_VARINT:
            tick["ltt"] = _as_signed_varint(value)
        elif field == 3 and wire == WIRE_VARINT:
            tick["ltq"] = _as_signed_varint(value)
        elif field == 4 and wire == WIRE_64BIT:
            tick["cp"] = _as_double(value)
    return tick


def _ltpc_from_feed(buf: bytes) -> dict[str, Any] | None:
    ltpc = None
    for field, wire, value in _iter_fields(buf):
        if field == 1 and wire == WIRE_LEN:
            ltpc = decode_ltpc(value)
        elif field == 2 and wire == WIRE_LEN and ltpc is None:
            ltpc = _ltpc_from_full_feed(value)
        elif field == 3 and wire == WIRE_LEN and ltpc is None:
            nested = None
            for nested_field, nested_wire, nested_value in _iter_fields(value):
                if nested_field == 1 and nested_wire == WIRE_LEN:
                    nested = decode_ltpc(nested_value)
            ltpc = nested
    return ltpc


def _ltpc_from_full_feed(buf: bytes) -> dict[str, Any] | None:
    for field, wire, value in _iter_fields(buf):
        if field in {1, 2} and wire == WIRE_LEN:
            for nested_field, nested_wire, nested_value in _iter_fields(value):
                if nested_field == 1 and nested_wire == WIRE_LEN:
                    return decode_ltpc(nested_value)
    return None


def _decode_map_entry(buf: bytes) -> tuple[str | None, bytes | None, int | None]:
    key = None
    message = None
    enum_value = None
    for field, wire, value in _iter_fields(buf):
        if field == 1 and wire == WIRE_LEN:
            key = value.decode("utf-8")
        elif field == 2 and wire == WIRE_LEN:
            message = value
        elif field == 2 and wire == WIRE_VARINT:
            enum_value = value
    return key, message, enum_value


def decode_feed_response(buf: bytes) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": None,
        "feeds": {},
        "current_ts": None,
        "segment_status": {},
    }
    for field, wire, value in _iter_fields(buf):
        if field == 1 and wire == WIRE_VARINT:
            payload["type"] = value
        elif field == 2 and wire == WIRE_LEN:
            key, message, _ = _decode_map_entry(value)
            if key and message is not None:
                ltpc = _ltpc_from_feed(message)
                if ltpc is not None:
                    payload["feeds"][key] = ltpc
        elif field == 3 and wire == WIRE_VARINT:
            payload["current_ts"] = _as_signed_varint(value)
        elif field == 4 and wire == WIRE_LEN:
            for nested_field, nested_wire, nested_value in _iter_fields(value):
                if nested_field == 1 and nested_wire == WIRE_LEN:
                    key, _, enum_value = _decode_map_entry(nested_value)
                    if key is not None and enum_value is not None:
                        payload["segment_status"][key] = enum_value
    return payload


def _encode_varint(value: int) -> bytes:
    if value < 0:
        value += 1 << 64
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value & 0x7F)
    return bytes(out)


def _encode_key(field: int, wire: int) -> bytes:
    return _encode_varint((field << 3) | wire)


def _encode_len(field: int, payload: bytes) -> bytes:
    return _encode_key(field, WIRE_LEN) + _encode_varint(len(payload)) + payload


def encode_ltpc(*, ltp: float, ltt: int, ltq: int, cp: float) -> bytes:
    return (
        _encode_key(1, WIRE_64BIT)
        + struct.pack("<d", float(ltp))
        + _encode_key(2, WIRE_VARINT)
        + _encode_varint(int(ltt))
        + _encode_key(3, WIRE_VARINT)
        + _encode_varint(int(ltq))
        + _encode_key(4, WIRE_64BIT)
        + struct.pack("<d", float(cp))
    )


def encode_feed_response(
    feeds: dict[str, dict[str, Any]],
    *,
    current_ts: int,
    feed_type: int = TYPE_LIVE,
) -> bytes:
    chunks = [_encode_key(1, WIRE_VARINT) + _encode_varint(feed_type)]
    for key, tick in feeds.items():
        ltpc = encode_ltpc(
            ltp=float(tick["ltp"]),
            ltt=int(tick["ltt"]),
            ltq=int(tick.get("ltq") or 0),
            cp=float(tick.get("cp") or tick["ltp"]),
        )
        feed = _encode_len(1, ltpc)
        entry = _encode_len(1, key.encode("utf-8")) + _encode_len(2, feed)
        chunks.append(_encode_len(2, entry))
    chunks.append(_encode_key(3, WIRE_VARINT) + _encode_varint(int(current_ts)))
    return b"".join(chunks)
