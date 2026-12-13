#!/usr/bin/env python3
"""Build small HEIF files with cyclic derived-image item references.

The box layout follows the parser in libheif 1.10.0 (ftyp, meta/hdlr/pitm/iloc/
iinf/infe, iref dimg, iprp/ipco/ispe, ipma). Identity items carry no coded
bytes. Overlay and grid items carry the small payload those decoders parse
before they recurse into the referenced item.
"""

import struct
import sys


def box(typ, payload):
    return struct.pack(">I4s", 8 + len(payload), typ) + payload


def fullbox(typ, version, flags, payload):
    return box(typ, struct.pack(">I", (version << 24) | flags) + payload)


def ftyp():
    # libheif accepts the file when mif1 is a compatible brand.
    return box(b"ftyp", b"mif1" + struct.pack(">I", 0) + b"mif1")


def hdlr():
    payload = struct.pack(">II", 0, int.from_bytes(b"pict", "big")) + (b"\x00" * 12) + b"\x00"
    return fullbox(b"hdlr", 0, 0, payload)


def pitm(item_id):
    return fullbox(b"pitm", 0, 0, struct.pack(">H", item_id))


def infe(item_id, item_type):
    payload = struct.pack(">HH", item_id, 0) + item_type + b"\x00"
    return fullbox(b"infe", 2, 0, payload)


def iinf(entries):
    return fullbox(b"iinf", 0, 0, struct.pack(">H", len(entries)) + b"".join(entries))


def ispe(width, height):
    return fullbox(b"ispe", 0, 0, struct.pack(">II", width, height))


def ipma(entries):
    body = struct.pack(">I", len(entries))
    for item_id, indices in entries:
        body += struct.pack(">HB", item_id, len(indices))
        for index in indices:
            body += struct.pack(">B", 0x80 | index)
    return fullbox(b"ipma", 0, 0, body)


def iref(refs):
    body = b""
    for src, dsts in refs:
        inner = struct.pack(">HH", src, len(dsts))
        for dst in dsts:
            inner += struct.pack(">H", dst)
        body += struct.pack(">I4s", 8 + len(inner), b"dimg") + inner
    return fullbox(b"iref", 0, 0, body)


def iloc_with_payloads(items):
    # offset_size=4, length_size=4, base_offset_size=0, version 0.
    body = struct.pack(">HH", 0x4400, len(items))
    for item_id, offset, length in items:
        body += struct.pack(">HHHII", item_id, 0, 1, offset, length)
    return fullbox(b"iloc", 0, 0, body)


def iloc_empty(item_ids):
    body = struct.pack(">HH", 0, len(item_ids))
    for item_id in item_ids:
        body += struct.pack(">HHH", item_id, 0, 0)
    return fullbox(b"iloc", 0, 0, body)


def properties(item_ids):
    associations = [(item_id, [1]) for item_id in item_ids]
    return box(b"iprp", box(b"ipco", ispe(1, 1)) + ipma(associations))


def build(item_types, refs, payloads):
    item_ids = sorted(item_types)
    primary = item_ids[0]
    infes = [infe(item_id, item_types[item_id]) for item_id in item_ids]
    if not payloads:
        meta_body = (
            struct.pack(">I", 0)
            + hdlr()
            + pitm(primary)
            + iloc_empty(item_ids)
            + iinf(infes)
            + iref(refs)
            + properties(item_ids)
        )
        return ftyp() + box(b"meta", meta_body)

    placeholder = iloc_with_payloads(
        [(item_id, 0, len(payloads[item_id])) for item_id in sorted(payloads)]
    )
    meta_body_len = (
        4
        + len(hdlr())
        + len(pitm(primary))
        + len(placeholder)
        + len(iinf(infes))
        + len(iref(refs))
        + len(properties(item_ids))
    )
    payload_at = len(ftyp()) + (8 + meta_body_len) + 8
    blob = b""
    located = []
    for item_id in sorted(payloads):
        data = payloads[item_id]
        located.append((item_id, payload_at, len(data)))
        blob += data
        payload_at += len(data)
    meta_body = (
        struct.pack(">I", 0)
        + hdlr()
        + pitm(primary)
        + iloc_with_payloads(located)
        + iinf(infes)
        + iref(refs)
        + properties(item_ids)
    )
    return ftyp() + box(b"meta", meta_body) + box(b"mdat", blob)


def overlay_payload():
    # version 0, 16-bit fields, 1x1 canvas, one image offset at (0, 0).
    return bytes([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0])


def grid_payload():
    # version 0, 16-bit fields, 1 row, 1 column, output size 1x1.
    return bytes([0, 0, 0, 0, 0, 1, 0, 1])


def broken_primary():
    # A non-image primary item. Reading this must fail and return.
    item = fullbox(
        b"infe",
        2,
        0,
        struct.pack(">HH", 1, 0) + b"mime" + b"\x00" + b"application/octet-stream\x00" + b"\x00",
    )
    meta_body = (
        struct.pack(">I", 0)
        + hdlr()
        + pitm(1)
        + iloc_empty([1])
        + iinf([item])
        + properties([1])
    )
    return ftyp() + box(b"meta", meta_body)


def main():
    kind = sys.argv[1]
    out = sys.argv[2]
    if kind == "iden-cycle":
        data = build({1: b"iden", 2: b"iden"}, [(1, [2]), (2, [1])], {})
    elif kind == "iden-self":
        data = build({1: b"iden"}, [(1, [1])], {})
    elif kind == "iovl-cycle":
        overlay = overlay_payload()
        data = build({1: b"iovl", 2: b"iovl"}, [(1, [2]), (2, [1])], {1: overlay, 2: overlay})
    elif kind == "grid-self":
        grid = grid_payload()
        data = build({1: b"grid"}, [(1, [1])], {1: grid})
    elif kind == "broken-primary":
        data = broken_primary()
    else:
        raise SystemExit("unknown kind %s" % kind)
    with open(out, "wb") as fh:
        fh.write(data)


if __name__ == "__main__":
    main()
