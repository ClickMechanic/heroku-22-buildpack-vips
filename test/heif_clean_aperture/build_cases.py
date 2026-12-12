#!/usr/bin/env python3
"""Build HEIF fixtures for the clean-aperture divide-by-zero tests.

The coded image is a 16x16 HEVC still (VPS, SPS, PPS, and one IDR slice).
libheif 1.10.0, the library in build/heroku-20.tar.gz, decodes it.
"""

import struct
import sys
from pathlib import Path

# Annex-B payload with start codes removed. NAL types: 32 VPS, 33 SPS, 34 PPS, 20 IDR.
VPS = bytes.fromhex("40010c01ffff0408000003009fa800000300001eba0240")
SPS = bytes.fromhex("4201010408000003009fa800000300001ea0884596eaaf2bc05a020000030002000003003210")
PPS = bytes.fromhex("4401c173c089")
IDR = bytes.fromhex("2801af78f70403ff4f3dfe96d43d277e")


def u32(n):
    return struct.pack(">I", n & 0xFFFFFFFF)


def u16(n):
    return struct.pack(">H", n & 0xFFFF)


def i32(n):
    return struct.pack(">i", int(n))


def box(typ, payload):
    return u32(8 + len(payload)) + typ + payload


def fullbox(typ, version, flags, payload):
    return box(typ, u32((version << 24) | (flags & 0xFFFFFF)) + payload)


def hvcc_box():
    def arr(nal_type, nal):
        return bytes([nal_type & 0x3F]) + u16(1) + u16(len(nal)) + nal

    head = bytearray()
    head.append(1)  # configurationVersion
    head.append(0x01)  # general_profile_idc = Main
    head += u32(0x60000000)
    head += b"\x00" * 6
    head.append(93)  # general_level_idc
    head += u16(0xF000)
    head.append(0xFC)
    head.append(0xFD)  # chroma 4:2:0
    head.append(0xF8)  # luma bit depth 8
    head.append(0xF8)  # chroma bit depth 8
    head += u16(0)
    head.append(0x03)  # lengthSizeMinusOne = 3 (4-byte NAL lengths)
    head.append(3)
    head += arr(32, VPS)
    head += arr(33, SPS)
    head += arr(34, PPS)
    return box(b"hvcC", bytes(head))


def heif(width_num, width_den, height_num, height_den,
         hoff_num, hoff_den, voff_num, voff_den,
         ispe_w, ispe_h, with_image):
    ftyp = box(b"ftyp", b"heic" + u32(0) + b"mif1" + b"heic")
    hdlr = fullbox(b"hdlr", 0, 0, u32(0) + b"pict" + u32(0) * 3 + b"\x00")
    pitm = fullbox(b"pitm", 0, 0, u16(1))
    infe = fullbox(b"infe", 2, 0, u16(1) + u16(0) + b"hvc1" + b"\x00")
    iinf = fullbox(b"iinf", 0, 0, u16(1) + infe)
    ispe = fullbox(b"ispe", 0, 0, u32(ispe_w) + u32(ispe_h))
    clap = box(b"clap", b"".join(i32(x) for x in (
        width_num, width_den, height_num, height_den,
        hoff_num, hoff_den, voff_num, voff_den)))

    sample = b""
    hvcc = b""
    if with_image:
        hvcc = hvcc_box()
        sample = u32(len(IDR)) + IDR

    props = ispe + clap + hvcc
    ipco = box(b"ipco", props)
    nprops = 2 + (1 if hvcc else 0)
    assoc = bytes([nprops] + list(range(1, nprops + 1)))
    ipma = fullbox(b"ipma", 0, 0, u32(1) + u16(1) + assoc)
    iprp = box(b"iprp", ipco + ipma)

    # iloc version 0, 4-byte offsets and lengths, one extent.
    iloc_prefix = u16(0x4400) + u16(1) + u16(1) + u16(0) + u16(1)
    before = hdlr + pitm
    after = iinf + iprp

    def assemble(offset):
        iloc = fullbox(b"iloc", 0, 0, iloc_prefix + u32(offset) + u32(len(sample)))
        meta = fullbox(b"meta", 0, 0, before + iloc + after)
        return ftyp + meta

    # The extent offset is an absolute file position. One pass is enough
    # because the iloc field width does not depend on the value.
    blob = assemble(0)
    data_off = len(blob) + 8
    blob = assemble(data_off)
    if sample:
        blob += box(b"mdat", sample)
    return blob


CASES = {
    # In-range clean aperture on a real 16x16 image. Must decode.
    "benign": dict(width_num=16, width_den=1, height_num=16, height_den=1,
                   hoff_num=0, hoff_den=1, voff_num=0, voff_den=1,
                   ispe_w=16, ispe_h=16, with_image=True),
    # Width fraction at the signed reduction boundary. Parsing keeps a
    # non-zero denominator; rounding during read divides by zero.
    "width-fraction": dict(width_num=-65536, width_den=1, height_num=2, height_den=1,
                           hoff_num=0, hoff_den=1, voff_num=0, voff_den=1,
                           ispe_w=2, ispe_h=2, with_image=False),
    # Same bug on the height fraction.
    "height-fraction": dict(width_num=2, width_den=1, height_num=-65536, height_den=1,
                            hoff_num=0, hoff_den=1, voff_num=0, voff_den=1,
                            ispe_w=2, ispe_h=2, with_image=False),
    # Horizontal offset 65536/1. Parsing accepts it. Cropping adds it to the
    # image width and the reducer halves the denominator to zero.
    "horizontal-offset": dict(width_num=16, width_den=1, height_num=16, height_den=1,
                              hoff_num=65536, hoff_den=1, voff_num=0, voff_den=1,
                              ispe_w=16, ispe_h=16, with_image=True),
    # Same bug on the vertical offset while cropping.
    "vertical-offset": dict(width_num=16, width_den=1, height_num=16, height_den=1,
                            hoff_num=0, hoff_den=1, voff_num=65536, voff_den=1,
                            ispe_w=16, ispe_h=16, with_image=True),
}


def main():
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, spec in CASES.items():
        path = out_dir / (name + ".heic")
        path.write_bytes(heif(**spec))
        print(path, path.stat().st_size)


if __name__ == "__main__":
    main()
