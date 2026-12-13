#!/usr/bin/env python3
"""Build a HEIF overlay whose child is 10-bit HEVC and whose alpha is 8-bit.

The item layout is the one libheif 1.10 reads: an 'iovl' primary item, a
'dimg' reference to the color 'hvc1', and an 'auxl' alpha image with the same
pixel size and aux type urn:mpeg:hevc:2015:auxid:1. The alpha sample is a
black frame and the overlay background is 0, so an in-bounds composite is
all zeros.
"""

import struct
import sys
from pathlib import Path


WIDTH = 128
HEIGHT = 128


def u8(n):
    return bytes([n & 0xFF])


def u16(n):
    return struct.pack(">H", n)


def u32(n):
    return struct.pack(">I", n)


def box(typ, payload):
    return u32(8 + len(payload)) + typ + payload


def full(typ, version, flags, payload):
    header = bytes([
        version & 0xFF,
        (flags >> 16) & 0xFF,
        (flags >> 8) & 0xFF,
        flags & 0xFF,
    ])
    return box(typ, header + payload)


def cstr(text):
    return text.encode("ascii") + b"\x00"


def infe(item_id, item_type):
    payload = u16(item_id) + u16(0) + item_type + cstr("")
    return full(b"infe", 2, 0, payload)


def iref_entry(typ, source, targets):
    body = u16(source) + u16(len(targets)) + b"".join(u16(t) for t in targets)
    return u32(8 + len(body)) + typ + body


def iloc_item(item_id, offset, length):
    return u16(item_id) + u16(0) + u16(1) + u32(offset) + u32(length)


def main():
    if len(sys.argv) != 3:
        print("usage: make_overlay.py FIXTURE_DIR OUTPUT", file=sys.stderr)
        return 2
    fixtures = Path(sys.argv[1])
    color_hvcc = (fixtures / "color10.hvcc").read_bytes()
    color_sample = (fixtures / "color10.sample").read_bytes()
    alpha_hvcc = (fixtures / "alpha8.hvcc").read_bytes()
    alpha_sample = (fixtures / "alpha8.sample").read_bytes()
    if (color_hvcc[17] & 7) + 8 <= 8 or (alpha_hvcc[17] & 7) + 8 != 8:
        print("fixtures are not a 10-bit color plane and an 8-bit alpha plane", file=sys.stderr)
        return 2

    # version 0, 16-bit fields, background RGBA 0, canvas, offset 0,0
    iovl = bytes([0, 0]) + (u16(0) * 4) + u16(WIDTH) + u16(HEIGHT) + u16(0) + u16(0)

    ispe = full(b"ispe", 0, 0, u32(WIDTH) + u32(HEIGHT))
    hvcc_color = box(b"hvcC", color_hvcc)
    hvcc_alpha = box(b"hvcC", alpha_hvcc)
    auxc = full(b"auxC", 0, 0, cstr("urn:mpeg:hevc:2015:auxid:1"))
    ipco = box(b"ipco", ispe + hvcc_color + hvcc_alpha + auxc)

    def assoc(essential, index):
        return bytes([((0x80 if essential else 0) | (index & 0x7F))])

    def entry(item_id, assocs):
        return u16(item_id) + u8(len(assocs)) + b"".join(assocs)

    ipma_payload = (
        u32(3)
        + entry(1, [assoc(True, 1)])
        + entry(2, [assoc(True, 1), assoc(True, 2)])
        + entry(3, [assoc(True, 1), assoc(True, 3), assoc(True, 4)])
    )
    ipma = full(b"ipma", 0, 0, ipma_payload)
    iprp = box(b"iprp", ipco + ipma)
    iinf = full(
        b"iinf",
        0,
        0,
        u16(3) + infe(1, b"iovl") + infe(2, b"hvc1") + infe(3, b"hvc1"),
    )
    iref = full(
        b"iref",
        0,
        0,
        iref_entry(b"dimg", 1, [2]) + iref_entry(b"auxl", 3, [2]),
    )
    pitm = full(b"pitm", 0, 0, u16(1))
    hdlr = full(b"hdlr", 0, 0, u32(0) + b"pict" + (u32(0) * 3) + cstr(""))
    ftyp = box(b"ftyp", b"heic" + u32(0) + b"heic" + b"mif1")

    meta_without_iloc = hdlr + pitm + iinf + iref + iprp
    iloc_box_len = 8 + 4 + 2 + 2 + 3 * 14
    meta_len = 8 + 4 + iloc_box_len + len(meta_without_iloc)
    mdat_offset = len(ftyp) + meta_len
    item1 = mdat_offset + 8
    item2 = item1 + len(iovl)
    item3 = item2 + len(color_sample)
    iloc_body = (
        u16((4 << 12) | (4 << 8))
        + u16(3)
        + iloc_item(1, item1, len(iovl))
        + iloc_item(2, item2, len(color_sample))
        + iloc_item(3, item3, len(alpha_sample))
    )
    iloc = full(b"iloc", 0, 0, iloc_body)
    if len(iloc) != iloc_box_len:
        print("iloc size changed", file=sys.stderr)
        return 2
    meta = full(b"meta", 0, 0, iloc + meta_without_iloc)
    if len(meta) != meta_len:
        print("meta size changed", file=sys.stderr)
        return 2
    mdat = box(b"mdat", iovl + color_sample + alpha_sample)
    Path(sys.argv[2]).write_bytes(ftyp + meta + mdat)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
