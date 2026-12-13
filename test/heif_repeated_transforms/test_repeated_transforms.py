#!/usr/bin/env python3
"""Security tests for repeated HEIF transform associations.

The heroku-20 archive vendors libheif. libvips heifload decodes with default
options, so geometric transforms stay enabled. A file may associate the same
rotation, mirror, or clean-aperture property once. Listing that association
again up to the ipma byte limit must not make the decoder walk the full image
once per association.

These tests fail while that walk is still performed. They pass when decoding
either rejects the repeated associations or finishes them in about the same
time as a single association. A legitimate one-association file must still
decode.
"""
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

from craft_heif import build_heif, encode_hevc_mp4, extract_hevc

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
ARCHIVE = os.path.join(REPO, "build", "heroku-20.tar.gz")

# Large enough that one full-frame transform is visible, small enough to run
# in a few seconds. 252 is the most copies that fit beside ispe, hvcC, and pixi
# in the one-byte ipma association count (255).
WIDTH = 2048
HEIGHT = 2048
KINDS = ("irot", "imir", "clap")
MANY = 252


def parse_decode(line):
    fields = {"message": ""}
    # message= may contain spaces and sits at the end.
    if " message=" in line:
        line, fields["message"] = line.split(" message=", 1)
    for part in line.split():
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        fields[key] = value
    if "seconds" not in fields or "status" not in fields:
        raise AssertionError("unparsed decoder output: %r" % fields)
    fields["seconds"] = float(fields["seconds"])
    return fields


def decode(decoder, lib_dir, path):
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = lib_dir + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    out = subprocess.check_output([decoder, path], env=env, text=True)
    return parse_decode(out.strip().splitlines()[-1])


def main():
    if not os.path.isfile(ARCHIVE):
        sys.exit("missing heroku-20 archive: %s" % ARCHIVE)

    work = tempfile.mkdtemp(prefix="heif-transform-")
    try:
        with tarfile.open(ARCHIVE, "r:gz") as tar:
            tar.extractall(work)
        prefix = os.path.join(work, "lib")
        include = os.path.join(work, "include")
        decoder = os.path.join(work, "decode_timed")
        subprocess.check_call(
            [
                "gcc",
                "-O2",
                "-I",
                include,
                os.path.join(HERE, "decode_timed.c"),
                "-L",
                prefix,
                "-Wl,-rpath-link," + prefix,
                "-lheif",
                "-lde265",
                "-o",
                decoder,
            ]
        )

        mp4_path = os.path.join(work, "frame.mp4")
        encode_hevc_mp4(mp4_path, WIDTH, HEIGHT)
        hvcc, sample, width, height = extract_hevc(open(mp4_path, "rb").read())
        if (width, height) != (WIDTH, HEIGHT):
            sys.exit("encoded frame is %sx%s, expected %sx%s" % (width, height, WIDTH, HEIGHT))

        failures = []
        for kind in KINDS:
            one_path = os.path.join(work, "%s-one.heic" % kind)
            many_path = os.path.join(work, "%s-many.heic" % kind)
            with open(one_path, "wb") as fh:
                fh.write(build_heif(sample, hvcc, width, height, kind, 1))
            with open(many_path, "wb") as fh:
                fh.write(build_heif(sample, hvcc, width, height, kind, MANY))

            one = decode(decoder, prefix, one_path)
            many = decode(decoder, prefix, many_path)
            print(
                "%s one=%s %.4fs many=%s %.4fs"
                % (kind, one["status"], one["seconds"], many["status"], many["seconds"])
            )

            if one["status"] != "ok":
                failures.append(
                    "%s: a single association must still decode, got %s %s"
                    % (kind, one["status"], one.get("message", ""))
                )
                continue
            if one.get("image") != "%dx%d" % (width, height):
                failures.append("%s: single association decoded as %s" % (kind, one.get("image")))
                continue

            # One association is the whole geometric result the decoder needs.
            # Hundreds more copies of that same property must not cost as much
            # as decoding the picture a second time. Rejecting the file during
            # parse is also fine: that returns before the pixel walk.
            if many["seconds"] >= one["seconds"] * 2:
                failures.append(
                    "%s: %d associations took %.4fs against %.4fs for one "
                    "(decoder repeated the full-image transform)"
                    % (kind, MANY, many["seconds"], one["seconds"])
                )

        if failures:
            print("FAIL")
            for item in failures:
                print(item)
            return 1
        print("PASS")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
