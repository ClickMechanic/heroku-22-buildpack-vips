#!/usr/bin/env python3
"""Build HEIF files that repeat one HEVC item, plus a single-image control.

The box layout is the one libheif 1.10.0 accepts: ftyp, meta (hdlr, pitm, iloc,
iinf, iref, iprp), and mdat. The HEVC configuration and sample are taken from an
ffmpeg MP4 tagged hvc1.
"""

import struct
import sys


def u8(n):
    return struct.pack(">B", n)


def u16(n):
    return struct.pack(">H", n)


def u32(n):
    return struct.pack(">I", n)


def fourcc(text):
    return text.encode("ascii")


def box(typ, payload):
    return u32(8 + len(payload)) + fourcc(typ) + payload


def fullbox(typ, version, flags, payload):
    return box(typ, u8(version) + (flags & 0xFFFFFF).to_bytes(3, "big") + payload)


def extract_hevc(mp4_path):
    data = open(mp4_path, "rb").read()
    found = {}

    def walk(start, end):
        i = start
        while i + 8 <= end:
            size = int.from_bytes(data[i : i + 4], "big")
            typ = data[i + 4 : i + 8]
            header = 8
            if size == 1:
                size = int.from_bytes(data[i + 8 : i + 16], "big")
                header = 16
            if size < header or i + size > end:
                return
            name = typ.decode("latin1")
            if name == "hvc1":
                found["hvc1"] = (i, size)
            elif name in ("stsz", "stco"):
                found[name] = i
            if name in ("moov", "trak", "mdia", "minf", "stbl"):
                walk(i + header, i + size)
            elif name == "stsd":
                walk(i + header + 8, i + size)
            elif name == "hvc1":
                walk(i + header + 78, i + size)
            i += size

    walk(0, len(data))
    hvc1_off, hvc1_size = found["hvc1"]
    hvcc = None
    i = hvc1_off + 8 + 78
    end = hvc1_off + hvc1_size
    while i + 8 <= end:
        size = int.from_bytes(data[i : i + 4], "big")
        if data[i + 4 : i + 8] == b"hvcC":
            hvcc = data[i + 8 : i + size]
        i += size
    stsz = found["stsz"]
    sample_size = int.from_bytes(data[stsz + 12 : stsz + 16], "big")
    sample_count = int.from_bytes(data[stsz + 16 : stsz + 20], "big")
    if sample_size == 0 or sample_count != 1:
        raise SystemExit("expected one constant-size HEVC sample")
    stco = found["stco"]
    sample_off = int.from_bytes(data[stco + 16 : stco + 20], "big")
    if hvcc is None:
        raise SystemExit("hvcC box not found")
    return hvcc, data[sample_off : sample_off + sample_size]


def infe(item_id, item_type):
    return fullbox("infe", 2, 0, u16(item_id) + u16(0) + item_type + b"\x00")


def iloc_item(item_id, offset, length):
    return u16(item_id) + u16(0) + u16(1) + u32(offset) + u32(length)


def ftyp_box():
    return box("ftyp", fourcc("heic") + u32(0) + fourcc("mif1") + fourcc("heic"))


def hdlr_box():
    return fullbox("hdlr", 0, 0, u32(0) + fourcc("pict") + (b"\x00" * 12) + b"\x00")


def assoc(item_id, indexes):
    raw = u16(item_id) + u8(len(indexes))
    for index, essential in indexes:
        raw += u8((0x80 if essential else 0) | (index & 0x7F))
    return raw


def build_single(hvcc, sample, width, height):
    ispe = fullbox("ispe", 0, 0, u32(width) + u32(height))
    pixi = fullbox("pixi", 0, 0, bytes([3, 8, 8, 8]))
    ipco = box("ipco", ispe + pixi + box("hvcC", hvcc))
    ipma = fullbox("ipma", 0, 0, u32(1) + assoc(1, [(1, True), (2, False), (3, True)]))
    iprp = box("iprp", ipco + ipma)
    iinf = fullbox("iinf", 0, 0, u16(1) + infe(1, b"hvc1"))
    pitm = fullbox("pitm", 0, 0, u16(1))
    iloc = fullbox(
        "iloc", 0, 0, u16((4 << 12) | (4 << 8)) + u16(1) + iloc_item(1, 0, len(sample))
    )
    meta = fullbox("meta", 0, 0, hdlr_box() + pitm + iloc + iinf + iprp)
    ftyp = ftyp_box()
    data_off = len(ftyp) + len(meta) + 8
    iloc = fullbox(
        "iloc",
        0,
        0,
        u16((4 << 12) | (4 << 8)) + u16(1) + iloc_item(1, data_off, len(sample)),
    )
    meta = fullbox("meta", 0, 0, hdlr_box() + pitm + iloc + iinf + iprp)
    return ftyp + meta + box("mdat", sample)


def build_derived(hvcc, sample, width, height, rows, cols, kind):
    tiles = rows * cols
    if kind == "grid":
        out_w = cols * width
        out_h = rows * height
        if out_w > 0xFFFF or out_h > 0xFFFF:
            derived = bytes([0, 1, rows - 1, cols - 1]) + u32(out_w) + u32(out_h)
        else:
            derived = bytes([0, 0, rows - 1, cols - 1]) + u16(out_w) + u16(out_h)
        derived_type = b"grid"
    elif kind == "iovl":
        out_w, out_h = width, height
        derived = bytearray([0, 0])
        derived += b"\x00\x00" * 4
        derived += u16(out_w) + u16(out_h)
        for _ in range(tiles):
            derived += u16(0) + u16(0)
        derived = bytes(derived)
        derived_type = b"iovl"
    else:
        raise SystemExit("unknown kind")

    ispe_derived = fullbox("ispe", 0, 0, u32(out_w) + u32(out_h))
    pixi = fullbox("pixi", 0, 0, bytes([3, 8, 8, 8]))
    ispe_coded = fullbox("ispe", 0, 0, u32(width) + u32(height))
    ipco = box("ipco", ispe_derived + pixi + ispe_coded + box("hvcC", hvcc))
    ipma = fullbox(
        "ipma",
        0,
        0,
        u32(2)
        + assoc(1, [(1, True), (2, False)])
        + assoc(2, [(3, True), (4, True), (2, False)]),
    )
    iprp = box("iprp", ipco + ipma)
    iinf = fullbox("iinf", 0, 0, u16(2) + infe(1, derived_type) + infe(2, b"hvc1"))
    dimg = box("dimg", u16(1) + u16(tiles) + (u16(2) * tiles))
    iref = fullbox("iref", 0, 0, dimg)
    pitm = fullbox("pitm", 0, 0, u16(1))
    iloc_items = iloc_item(1, 0, len(derived)) + iloc_item(2, 0, len(sample))
    iloc = fullbox("iloc", 0, 0, u16((4 << 12) | (4 << 8)) + u16(2) + iloc_items)
    meta = fullbox("meta", 0, 0, hdlr_box() + pitm + iloc + iinf + iref + iprp)
    ftyp = ftyp_box()
    data_off = len(ftyp) + len(meta) + 8
    iloc_items = iloc_item(1, data_off, len(derived)) + iloc_item(
        2, data_off + len(derived), len(sample)
    )
    iloc = fullbox("iloc", 0, 0, u16((4 << 12) | (4 << 8)) + u16(2) + iloc_items)
    meta = fullbox("meta", 0, 0, hdlr_box() + pitm + iloc + iinf + iref + iprp)
    if len(ftyp) + len(meta) + 8 != data_off:
        raise SystemExit("iloc offsets drifted")
    return ftyp + meta + box("mdat", derived + sample)


def main():
    if len(sys.argv) != 8:
        raise SystemExit(
            "usage: build_heif.py MP4 KIND ROWS COLS WIDTH HEIGHT OUT"
        )
    mp4, kind, rows, cols, width, height, out = sys.argv[1:]
    rows, cols, width, height = int(rows), int(cols), int(width), int(height)
    hvcc, sample = extract_hevc(mp4)
    if kind == "single":
        blob = build_single(hvcc, sample, width, height)
    else:
        blob = build_derived(hvcc, sample, width, height, rows, cols, kind)
    open(out, "wb").write(blob)
    print(f"{kind} {rows}x{cols} bytes {len(blob)}")


if __name__ == "__main__":
    main()
