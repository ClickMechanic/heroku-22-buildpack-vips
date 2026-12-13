#!/usr/bin/env python3
"""Build HEIC inputs for the signed pixel-offset test.

The container 'ispe' size is what libheif 1.10.0 and libvips compare to the
image-size limit. The HEVC sequence header is a separate size, patched here
inside a real 64x64 bitstream, and is what libde265 allocates and decodes.
"""

import struct
import sys


def u32(n):
    return struct.pack(">I", n)


def u16(n):
    return struct.pack(">H", n)


def u8(n):
    return struct.pack("B", n)


def box(typ, payload):
    return u32(8 + len(payload)) + typ + payload


def fullbox(typ, version, flags, payload):
    hdr = bytes(
        [
            version & 0xFF,
            (flags >> 16) & 0xFF,
            (flags >> 8) & 0xFF,
            flags & 0xFF,
        ]
    )
    return box(typ, hdr + payload)


def split_annexb(data):
    starts = []
    i = 0
    while i < len(data) - 3:
        if data[i : i + 4] == b"\x00\x00\x00\x01":
            starts.append(i + 4)
            i += 4
        elif data[i : i + 3] == b"\x00\x00\x01":
            starts.append(i + 3)
            i += 3
        else:
            i += 1
    nals = []
    for n, start in enumerate(starts):
        if n + 1 < len(starts):
            nxt = starts[n + 1]
            sc = 4 if data[nxt - 4 : nxt] == b"\x00\x00\x00\x01" else 3
            end = nxt - sc
        else:
            end = len(data)
        nals.append(data[start:end])
    return nals


def bits_of(data):
    out = []
    for byte in data:
        for i in range(7, -1, -1):
            out.append((byte >> i) & 1)
    return out


def rbsp_from_payload(payload):
    body = payload[2:]
    out = bytearray()
    i = 0
    while i < len(body):
        if i + 2 < len(body) and body[i] == 0 and body[i + 1] == 0 and body[i + 2] == 3:
            out += bytes([0, 0])
            i += 3
        else:
            out.append(body[i])
            i += 1
    return bytes(out)


def add_epb(rbsp):
    out = bytearray()
    zeros = 0
    for byte in rbsp:
        if zeros >= 2 and byte <= 3:
            out.append(3)
            zeros = 0
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def emit_uvlc(val, dest):
    x = val + 1
    z = x.bit_length() - 1
    dest += [0] * z
    dest.append(1)
    for i in range(z - 1, -1, -1):
        dest.append((x >> i) & 1)


class BR:
    def __init__(self, bits):
        self.bits = bits
        self.p = 0

    def bit(self):
        v = self.bits[self.p]
        self.p += 1
        return v

    def bitsn(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | self.bit()
        return v

    def uvlc(self):
        z = 0
        while self.bit() == 0:
            z += 1
        return (1 << z) - 1 + (self.bitsn(z) if z else 0)


def rewrite_sps(annexb, width, height, chroma, bit_depth):
    """Return annex-B bytes with the SPS size, chroma, and bit depth replaced."""
    parts = []
    data = annexb
    starts = []
    i = 0
    while i < len(data) - 3:
        if data[i : i + 4] == b"\x00\x00\x00\x01":
            starts.append((i, 4))
            i += 4
        elif data[i : i + 3] == b"\x00\x00\x01":
            starts.append((i, 3))
            i += 3
        else:
            i += 1
    for n, (off, sc) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(data)
        parts.append((data[off : off + sc], data[off + sc : end]))

    out = bytearray()
    for sc, payload in parts:
        typ = (payload[0] >> 1) & 0x3F
        if typ != 33:
            out += sc + payload
            continue
        rb = rbsp_from_payload(payload)
        bits = bits_of(rb)
        br = BR(bits)
        br.bitsn(4 + 3 + 1)
        br.bitsn(2 + 1 + 5 + 32 + 4 + 44 + 8)
        br.uvlc()
        pre = br.p
        old_chroma = br.uvlc()
        if old_chroma == 3:
            raise SystemExit("fixture SPS uses separate colour planes")
        br.uvlc()
        br.uvlc()
        if br.bit() != 0:
            raise SystemExit("fixture SPS uses a conformance window")
        br.uvlc()
        br.uvlc()
        tail = br.p
        new = bits[:pre]
        emit_uvlc(chroma, new)
        emit_uvlc(width, new)
        emit_uvlc(height, new)
        new.append(0)
        emit_uvlc(bit_depth - 8, new)
        emit_uvlc(bit_depth - 8, new)
        new += bits[tail:]
        raw = bytearray()
        for i in range(0, len(new), 8):
            chunk = new[i : i + 8]
            if len(chunk) < 8:
                chunk += [0] * (8 - len(chunk))
            v = 0
            for b in chunk:
                v = (v << 1) | b
            raw.append(v)
        out += sc + payload[:2] + add_epb(bytes(raw))
    return bytes(out)


def hvcc(nals, bit_depth, chroma):
    conf = bytearray()
    conf += u8(1)
    conf += u8(1)
    conf += u32(0x60000000)
    conf += b"\x00" * 6
    conf += u8(153)
    conf += u16(0xF000)
    conf += u8(0xFC)
    conf += u8(0xFC | (chroma & 3))
    conf += u8(0xF8 | ((bit_depth - 8) & 7))
    conf += u8(0xF8 | ((bit_depth - 8) & 7))
    conf += u16(0)
    conf += u8((1 << 3) | (1 << 2) | 3)
    arrays = [n for n in nals if ((n[0] >> 1) & 0x3F) in (32, 33, 34)]
    conf += u8(len(arrays))
    for nal in arrays:
        typ = (nal[0] >> 1) & 0x3F
        conf += u8(typ & 0x3F)
        conf += u16(1)
        conf += u16(len(nal))
        conf += nal
    return box(b"hvcC", bytes(conf))


def heic_from_annexb(annexb, ispe_w, ispe_h, bit_depth, chroma):
    nals = split_annexb(annexb)
    slices = [n for n in nals if ((n[0] >> 1) & 0x3F) not in (32, 33, 34, 39, 40)]
    mdat_payload = b"".join(u32(len(n)) + n for n in slices)
    ftyp = box(b"ftyp", b"mif1" + u32(0) + b"mif1" + b"heic")
    hdlr = fullbox(b"hdlr", 0, 0, u32(0) + b"pict" + u32(0) * 3 + b"\x00")
    pitm = fullbox(b"pitm", 0, 0, u16(1))
    iloc_inner = (
        u16((4 << 12) | (4 << 8))
        + u16(1)
        + u16(1)
        + u16(0)
        + u16(1)
        + u32(0)
        + u32(len(mdat_payload))
    )
    iloc = fullbox(b"iloc", 0, 0, iloc_inner)
    infe = fullbox(b"infe", 2, 0, u16(1) + u16(0) + b"hvc1" + b"\x00")
    iinf = fullbox(b"iinf", 0, 0, u16(1) + infe)
    ipco = box(
        b"ipco",
        hvcc(nals, bit_depth, chroma) + fullbox(b"ispe", 0, 0, u32(ispe_w) + u32(ispe_h)),
    )
    ipma = fullbox(b"ipma", 0, 0, u32(1) + u16(1) + u8(2) + u8(0x80 | 1) + u8(0x80 | 2))
    meta = fullbox(b"meta", 0, 0, hdlr + pitm + iloc + iinf + box(b"iprp", ipco + ipma))
    blob = bytearray(ftyp + meta + u32(8 + len(mdat_payload)) + b"mdat" + mdat_payload)
    payload_off = len(ftyp) + len(meta) + 8
    needle = u32(0) + u32(len(mdat_payload))
    idx = blob.find(needle)
    if idx < 0:
        raise SystemExit("iloc offset placeholder missing")
    blob[idx : idx + 4] = u32(payload_off)
    return bytes(blob)


def main():
    fixture, kind, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    annexb = open(fixture, "rb").read()
    if kind == "safe":
        # Unmodified 64x64 8-bit 4:2:0 frame. ispe matches the sequence header.
        blob = heic_from_annexb(annexb, 64, 64, 8, 1)
    elif kind == "oversize-ispe":
        # Container size above the 16384-pixel cap libvips installs.
        blob = heic_from_annexb(annexb, 20000, 20000, 8, 1)
    elif kind == "wide-8bit":
        # Both sides above the signed 32-bit stride*row threshold, 8-bit.
        patched = rewrite_sps(annexb, 46344, 46344, 1, 8)
        blob = heic_from_annexb(patched, 64, 64, 8, 1)
    elif kind == "wide-16bit":
        # 16-bit pixels make the wrapped allocation small enough to succeed,
        # while row offsets still do not fit in a signed 32-bit byte offset.
        # ispe stays under the container cap.
        patched = rewrite_sps(annexb, 46344, 46344, 0, 16)
        blob = heic_from_annexb(patched, 64, 64, 16, 0)
    else:
        raise SystemExit("unknown kind " + kind)
    open(out_path, "wb").write(blob)
    print(kind, out_path, len(blob))


if __name__ == "__main__":
    main()
