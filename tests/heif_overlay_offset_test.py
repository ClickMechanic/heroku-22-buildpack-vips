#!/usr/bin/env python3
"""Security tests for overlay offsets in the vendored HEIF decoder.

The heroku-20 archive is what bin/compile installs onto the dyno library
path. These tests decode HEIF files through that libheif, the same entry
libvips uses (heif_decode_image on the primary item).

An in-range overlay must decode to its canvas. An overlay whose horizontal
or vertical offset plus the overlay size overflows a signed 32-bit add must
not crash the process and must not return an image larger than the canvas.

The overflowing cases fail while the vendored decoder still copies from the
unchecked offset.
"""

import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ARCHIVE = os.path.join(ROOT, "build", "heroku-20.tar.gz")
HEVC = os.path.join(os.path.dirname(__file__), "fixtures", "red-64x64.hevc")
CANVAS = 32
# Top of the positive signed 32-bit range. Adding any positive width overflows.
OVERFLOW_OFFSET = 0x7FFFFFFF


def u32(value):
    return struct.pack(">I", value & 0xFFFFFFFF)


def u16(value):
    return struct.pack(">H", value & 0xFFFF)


def i32(value):
    return struct.pack(">i", value)


def box(box_type, payload, full=False, version=0, flags=0):
    body = payload
    if full:
        body = bytes(
            (
                version & 0xFF,
                (flags >> 16) & 0xFF,
                (flags >> 8) & 0xFF,
                flags & 0xFF,
            )
        ) + payload
    return u32(8 + len(body)) + box_type + body


def cstring(text):
    return text.encode("ascii") + b"\x00"


def annexb_nals(data):
    starts = []
    i = 0
    while True:
        found = data.find(b"\x00\x00\x01", i)
        if found < 0:
            break
        start = found + 3
        if found > 0 and data[found - 1] == 0:
            start = found + 3
            code_at = found - 1
        else:
            code_at = found
        starts.append((code_at, start))
        i = start
    nals = []
    for index, (_, start) in enumerate(starts):
        end = starts[index + 1][0] if index + 1 < len(starts) else len(data)
        nal = data[start:end]
        if nal:
            nals.append(nal)
    return nals


def hvc_config(parameter_sets):
    """hvcC payload. Profile fields are not consulted by the decoder; the
    parameter-set NAL units are what libde265 decodes."""
    arrays = b""
    for nal in parameter_sets:
        nal_type = (nal[0] >> 1) & 0x3F
        arrays += bytes((nal_type,)) + u16(1) + u16(len(nal)) + nal
    # configuration_version, profile byte (Main), compatibility flags,
    # 6 constraint bytes, level, segmentation, parallelism, chroma 4:2:0,
    # 8-bit luma, 8-bit chroma, frame rate, lengthSizeMinusOne = 3.
    header = bytes(
        (
            1,
            1,
            0x60,
            0x00,
            0x00,
            0x00,
            0,
            0,
            0,
            0,
            0,
            0,
            93,
        )
    )
    header += u16(0xF000) + bytes((0xFC, 0xFD, 0xF8, 0xF8)) + u16(0) + bytes((3,))
    header += bytes((len(parameter_sets),))
    return header + arrays


def length_prefixed(nals):
    payload = b""
    for nal in nals:
        payload += u32(len(nal)) + nal
    return payload


def build_heif(sample, parameter_sets, primary, dx, dy):
    """primary is 'hvc1' or 'iovl'. Overlay offsets are 32-bit."""
    hvcc = box(b"hvcC", hvc_config(parameter_sets))
    ispe_coded = box(b"ispe", u32(64) + u32(64), full=True)
    ispe_canvas = box(b"ispe", u32(CANVAS) + u32(CANVAS), full=True)

    if primary == "hvc1":
        properties = hvcc + ispe_coded
        ipma_entries = u32(1) + u16(1) + bytes((2, 0x81, 0x82))
        items = ("hvc1",)
        payloads = {1: sample}
        primary_id = 1
    else:
        # flags bit 0 selects 32-bit fields. Background is four 16-bit channels.
        overlay = bytes((0, 1)) + (b"\x00\x00" * 4) + u32(CANVAS) + u32(CANVAS)
        overlay += i32(dx) + i32(dy)
        properties = hvcc + ispe_coded + ispe_canvas
        # item 1 uses the canvas ispe (property 3). item 2 uses hvcC and ispe.
        ipma_entries = (
            u32(2)
            + u16(1)
            + bytes((1, 0x83))
            + u16(2)
            + bytes((2, 0x81, 0x82))
        )
        items = ("iovl", "hvc1")
        payloads = {1: overlay, 2: sample}
        primary_id = 1

    infe_boxes = b""
    for item_id, item_type in enumerate(items, start=1):
        hidden = item_type == "hvc1" and primary == "iovl"
        infe_boxes += box(
            b"infe",
            u16(item_id) + u16(0) + item_type.encode("ascii") + cstring(""),
            full=True,
            version=2,
            flags=1 if hidden else 0,
        )

    # iloc version 0, 4-byte offsets and lengths, 4-byte base offset.
    # base offsets are patched after the file layout is known.
    iloc_body = bytes((0x44, 0x40)) + u16(len(payloads))
    base_patch_at = []
    for item_id in sorted(payloads):
        iloc_body += u16(item_id) + u16(0)
        base_patch_at.append(len(iloc_body))
        iloc_body += u32(0) + u16(1) + u32(0) + u32(len(payloads[item_id]))
    iloc = box(b"iloc", iloc_body, full=True)

    iinf = box(b"iinf", u16(len(items)) + infe_boxes, full=True)
    hdlr = box(b"hdlr", u32(0) + b"pict" + (b"\x00" * 12) + cstring(""), full=True)
    pitm = box(b"pitm", u16(primary_id), full=True)
    ipco = box(b"ipco", properties)
    ipma = box(b"ipma", ipma_entries, full=True)
    iprp = box(b"iprp", ipco + ipma)

    children = hdlr + pitm + iloc + iinf
    if primary == "iovl":
        # dimg from the overlay item to the coded image.
        single = u32(14) + b"dimg" + u16(1) + u16(1) + u16(2)
        children += box(b"iref", single, full=True)
    children += iprp
    meta = box(b"meta", children, full=True)
    ftyp = box(b"ftyp", b"heic" + u32(0) + b"mif1" + b"heic")

    mdat_payload = b"".join(payloads[item_id] for item_id in sorted(payloads))
    mdat = box(b"mdat", mdat_payload)
    data = bytearray(ftyp + meta + mdat)

    # File offset of the first mdat byte, then each item in order.
    mdat_data_at = len(ftyp) + len(meta) + 8
    # iloc starts after ftyp + meta header (12) + hdlr + pitm.
    iloc_payload_at = len(ftyp) + 12 + len(hdlr) + len(pitm) + 12
    cursor = mdat_data_at
    for item_id, patch in zip(sorted(payloads), base_patch_at):
        struct.pack_into(">I", data, iloc_payload_at + patch, cursor)
        cursor += len(payloads[item_id])
    return bytes(data)


def find_libstdcxx():
    """Directory that contains the libstdc++ linker script, when the default
    compiler search path does not."""
    roots = "/usr/lib/gcc/x86_64-linux-gnu"
    if not os.path.isdir(roots):
        return None
    for name in sorted(os.listdir(roots), reverse=True):
        if os.path.isfile(os.path.join(roots, name, "libstdc++.so")):
            return os.path.join(roots, name)
    return None


def run_decoder(decoder, path, mode, library_dir):
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = library_dir + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    completed = subprocess.run(
        [decoder, path, mode],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return completed


def main():
    if not os.path.isfile(ARCHIVE):
        print("missing vendored archive", ARCHIVE, file=sys.stderr)
        return 1
    nals = annexb_nals(open(HEVC, "rb").read())
    by_type = {}
    for nal in nals:
        by_type.setdefault((nal[0] >> 1) & 0x3F, []).append(nal)
    parameter_sets = by_type.get(32, []) + by_type.get(33, []) + by_type.get(34, [])
    sample_nals = [nal for nal in nals if ((nal[0] >> 1) & 0x3F) not in (32, 33, 34)]
    if not parameter_sets or not sample_nals:
        print("fixture is missing HEVC parameter sets or a coded picture", file=sys.stderr)
        return 1
    sample = length_prefixed(sample_nals)

    with tempfile.TemporaryDirectory(prefix="vips-heif-") as tmp:
        subprocess.check_call(["tar", "-xzf", ARCHIVE, "-C", tmp])
        vendor = os.path.join(tmp, "lib")
        decoder = os.path.join(tmp, "decode_heif")
        link = [
            "c++",
            "-O2",
            "-I" + os.path.join(tmp, "include"),
            os.path.join(ROOT, "tests", "decode_heif.c"),
            "-o",
            decoder,
            "-L" + vendor,
        ]
        stdc = find_libstdcxx()
        if stdc:
            link.append("-L" + stdc)
        link.extend(
            [
                "-lheif",
                "-lde265",
                "-lpthread",
                "-lm",
                "-Wl,-rpath," + vendor,
            ]
        )
        subprocess.check_call(link)

        slug = os.path.join(tmp, "slug")
        cache = os.path.join(tmp, "cache")
        os.makedirs(cache)
        env = os.environ.copy()
        env["STACK"] = "heroku-20"
        subprocess.check_call(
            ["bash", os.path.join(ROOT, "bin", "compile"), slug, cache],
            env=env,
            cwd=tmp,
        )
        installed = os.path.join(slug, "vendor", "vips", "lib", "libheif.so.1")
        if not os.path.exists(installed):
            print("bin/compile did not install libheif onto the slug", file=sys.stderr)
            return 1
        profile = open(
            os.path.join(slug, ".profile.d", "vips.sh"), encoding="utf-8"
        ).read()
        if "/app/vendor/vips/lib" not in profile:
            print("runtime profile does not put the vendored lib on the loader path", file=sys.stderr)
            return 1

        cases = [
            ("coded-image", "hvc1", 0, 0, "expect-image"),
            ("overlay-inside", "iovl", 0, 0, "expect-image"),
            ("overlay-horizontal-overflow", "iovl", OVERFLOW_OFFSET, 0, "allow-error"),
            ("overlay-vertical-overflow", "iovl", 0, OVERFLOW_OFFSET, "allow-error"),
        ]
        failed = False
        for name, primary, dx, dy, mode in cases:
            path = os.path.join(tmp, name + ".heic")
            with open(path, "wb") as handle:
                handle.write(build_heif(sample, parameter_sets, primary, dx, dy))
            completed = run_decoder(decoder, path, mode, vendor)
            signal = -completed.returncode if completed.returncode < 0 else 0
            ok = completed.returncode == 0
            print(
                "%s: exit=%s signal=%s"
                % (name, completed.returncode, signal)
            )
            sys.stdout.write(completed.stdout)
            sys.stderr.write(completed.stderr)
            if not ok:
                failed = True
                print("FAIL", name)
        return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.TimeoutExpired as exc:
        print("decoder timed out:", exc.cmd, file=sys.stderr)
        sys.exit(1)
