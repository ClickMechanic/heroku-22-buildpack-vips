#!/usr/bin/env python3
"""Security property for the heroku-20 libheif/libde265 archive.

One HEIF image item must not make the HEVC decoder run every coded picture
inside that item when the caller receives a single frame. The heroku-20
archive is what bin/compile places on the dyno library path.

The check fails while that archive still decodes every picture. It passes
when loading the same item stops short of decoding every extra picture,
including when the load is refused before those pictures are decoded.
"""

import os
import re
import struct
import subprocess
import sys
import tarfile
import tempfile

# 64x64 all-intra HEVC access unit (VPS, SPS, PPS, IDR slice).
VPS = bytes.fromhex("40010c01ffff0408000003009fa800000300001eba0240")
SPS = bytes.fromhex(
    "4201010408000003009fa800000300001ea020810596ea4932bc05a02000000300200000030021"
)
PPS = bytes.fromhex("4401c172b02240")
# Two different IDR slices that share those parameter sets.
RED_SLICE = bytes.fromhex("2801af78eb0201ffedd1fff693e97b61ad45479c")
BLUE_SLICE = bytes.fromhex("2801af78eb0201fff6011a0f49963f7acd45479c")

PICTURE_COUNT = 32
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVE = os.path.join(REPO_ROOT, "build", "heroku-20.tar.gz")


def u8(n):
    return struct.pack(">B", n)


def u16(n):
    return struct.pack(">H", n)


def u32(n):
    return struct.pack(">I", n)


def box(typ, payload):
    return u32(8 + len(payload)) + typ + payload


def fullbox(typ, version, flags, payload):
    return box(typ, u32((version << 24) | flags) + payload)


def nal_type(nal):
    return (nal[0] >> 1) & 0x3F


def hvc_config(vps, sps, pps):
    header = bytearray()
    header += u8(1)  # configurationVersion
    header += u8(1)  # general_profile_idc
    header += u32(0x60000000)
    header += b"\x00" * 6
    header += u8(93)
    header += u16(0xF000)
    header += u8(0xFC)
    header += u8(0xFC | 1)  # chroma 4:2:0
    header += u8(0xF8)
    header += u8(0xF8)
    header += u16(0)
    header += u8((1 << 3) | 3)  # lengthSizeMinusOne = 3
    arrays = b""
    for nal in (vps, sps, pps):
        arrays += u8(nal_type(nal)) + u16(1) + u16(len(nal)) + nal
    header += u8(3)
    return box(b"hvcC", bytes(header) + arrays)


def heic_with_slices(slices):
    """One hvc1 item. Parameter sets live in hvcC; slices are the item data."""
    coded = b"".join(u32(len(s)) + s for s in slices)
    hvcc = hvc_config(VPS, SPS, PPS)
    ispe = fullbox(b"ispe", 0, 0, u32(64) + u32(64))
    ipco = box(b"ipco", hvcc + ispe)
    ipma = fullbox(b"ipma", 0, 0, u32(1) + u16(1) + u8(2) + u8(0x81) + u8(0x82))
    iprp = box(b"iprp", ipco + ipma)
    infe = fullbox(b"infe", 2, 0, u16(1) + u16(0) + b"hvc1" + b"\x00")
    iinf = fullbox(b"iinf", 0, 0, u16(1) + infe)
    iloc_fixed = u16((4 << 12) | (4 << 8)) + u16(1) + u16(1) + u16(0) + u16(1)
    pitm = fullbox(b"pitm", 0, 0, u16(1))
    hdlr = fullbox(b"hdlr", 0, 0, u32(0) + b"pict" + b"\x00" * 12 + b"\x00")
    iloc = fullbox(b"iloc", 0, 0, iloc_fixed + u32(0) + u32(len(coded)))
    meta = fullbox(b"meta", 0, 0, hdlr + pitm + iloc + iinf + iprp)
    ftyp = box(b"ftyp", b"heic" + u32(0) + b"mif1" + b"heic")
    mdat_off = len(ftyp) + len(meta) + 8
    iloc = fullbox(b"iloc", 0, 0, iloc_fixed + u32(mdat_off) + u32(len(coded)))
    meta = fullbox(b"meta", 0, 0, hdlr + pitm + iloc + iinf + iprp)
    return ftyp + meta + box(b"mdat", coded)


def parse_result(text):
    line = text.strip().splitlines()[-1]
    fields = {}
    for part in line.split():
        key, value = part.split("=", 1)
        fields[key] = value
    pixel = tuple(int(n) for n in fields["pixel"].split(","))
    return {
        "top": int(fields["top"]),
        "handle_w": int(fields["handle_w"]),
        "handle_h": int(fields["handle_h"]),
        "decode_code": int(fields["decode_code"]),
        "img_w": int(fields["img_w"]),
        "img_h": int(fields["img_h"]),
        "pixel": pixel,
    }


def compile_and_run(libdir, includedir, heic_path, work):
    probe = os.path.join(work, "probe")
    counter = os.path.join(work, "count.so")
    tests = os.path.join(REPO_ROOT, "tests")
    subprocess.check_call(
        [
            "cc",
            "-O2",
            "-o",
            probe,
            os.path.join(tests, "hevc_picture_count_probe.c"),
            "-I" + includedir,
            "-L" + libdir,
            "-lheif",
            "-lde265",
            "-Wl,-rpath," + libdir,
        ]
    )
    subprocess.check_call(
        [
            "cc",
            "-shared",
            "-fPIC",
            "-o",
            counter,
            os.path.join(tests, "hevc_picture_count_count.c"),
            "-ldl",
        ]
    )
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = libdir
    env["LD_PRELOAD"] = counter
    proc = subprocess.run(
        [probe, heic_path],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit("probe failed to run the vendored libheif: exit %s" % proc.returncode)
    match = re.search(r"COUNTS decode=(\d+)", proc.stderr)
    if not match:
        sys.stderr.write(proc.stderr)
        raise SystemExit("decoder call counter produced no count")
    result = parse_result(proc.stdout)
    result["decode_calls"] = int(match.group(1))
    return result


def main():
    if not os.path.isfile(ARCHIVE):
        raise SystemExit("missing vendored archive %s" % ARCHIVE)

    with tempfile.TemporaryDirectory(prefix="hevc-picture-count-") as work:
        with tarfile.open(ARCHIVE, "r:gz") as tar:
            tar.extractall(work)
        libdir = os.path.join(work, "lib")
        includedir = os.path.join(work, "include")

        one_path = os.path.join(work, "one.heic")
        many_path = os.path.join(work, "many.heic")
        with open(one_path, "wb") as fh:
            fh.write(heic_with_slices([RED_SLICE]))
        # One image item: every picture but the last is a different slice,
        # and the item is still a single top-level image.
        slices = [RED_SLICE] * (PICTURE_COUNT - 1) + [BLUE_SLICE]
        with open(many_path, "wb") as fh:
            fh.write(heic_with_slices(slices))

        one = compile_and_run(libdir, includedir, one_path, work)
        many = compile_and_run(libdir, includedir, many_path, work)

    print("one picture: %s" % one)
    print("many pictures (%d): %s" % (PICTURE_COUNT, many))

    if one["decode_code"] != 0 or one["img_w"] != 64 or one["img_h"] != 64:
        raise SystemExit("a single coded picture no longer decodes; the archive cannot be checked")
    if many["top"] != 1:
        raise SystemExit("fixture built more than one top-level image")

    if many["decode_code"] == 0:
        if many["img_w"] != one["img_w"] or many["img_h"] != one["img_h"]:
            raise SystemExit(
                "one image item returned a frame whose size is not the single coded picture"
            )

    # Each extra coded picture in the vulnerable decoder costs at least one
    # additional de265_decode call. Staying under that line means the library
    # did not walk every picture in the item.
    limit = one["decode_calls"] + (PICTURE_COUNT - 1)
    if many["decode_calls"] >= limit:
        print(
            "FAIL: %d coded pictures in one image item caused %d de265_decode calls "
            "(single picture used %d; bound is %d)"
            % (PICTURE_COUNT, many["decode_calls"], one["decode_calls"], limit)
        )
        return 1

    print(
        "PASS: %d coded pictures caused %d de265_decode calls, under the bound %d"
        % (PICTURE_COUNT, many["decode_calls"], limit)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
