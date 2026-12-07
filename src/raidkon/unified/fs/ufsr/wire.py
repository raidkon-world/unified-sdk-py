from __future__ import annotations

import struct


def u8(data: bytes | memoryview, offset: int) -> int:
    return data[offset]


def u16le(data: bytes | memoryview, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def u32le(data: bytes | memoryview, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def u64le(data: bytes | memoryview, offset: int) -> int:
    return struct.unpack_from("<Q", data, offset)[0]


def pack_u8(value: int) -> bytes:
    return bytes([value & 0xFF])


def pack_u16le(value: int) -> bytes:
    return struct.pack("<H", value)


def pack_u32le(value: int) -> bytes:
    return struct.pack("<I", value)


def pack_u64le(value: int) -> bytes:
    return struct.pack("<Q", value)


def pack_u(bits: int, value: int) -> bytes:
    nbytes = (bits + 7) // 8
    out = bytearray(nbytes)
    for i in range(nbytes):
        out[i] = (value >> (8 * i)) & 0xFF
    return bytes(out)


def u_le(data: bytes | memoryview, offset: int, bits: int) -> int:
    nbytes = (bits + 7) // 8
    value = 0
    for i in range(nbytes):
        value |= data[offset + i] << (8 * i)
    return value
