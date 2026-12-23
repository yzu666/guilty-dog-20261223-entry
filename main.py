#!/usr/bin/env python3
"""Write the guilty-dog Christmas picture to /output/entry.png.

The picture ships in this repository as scene.jpg: a 1024x1024 JPEG
well under the gate's 1 MiB cap. The gate accepts a whole PNG or JPEG
at /output/entry.png, so this program validates the asset against
those exact conditions (JPEG magic, byte cap, dimensions parsed from
the JPEG start-of-frame marker) and then copies the bytes out,
failing loudly rather than emitting an invalid entry if the asset is
ever corrupted or swapped. OUTPUT_PATH overrides the destination for
local testing; the grader runs with no override.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "scene.jpg")
# Gate conditions checked in main(): at most 1 MiB, exactly 1024x1024.
MAX_BYTES = 1048576
WANT_WIDTH = 1024
WANT_HEIGHT = 1024


def jpeg_dimensions(data):
    """Return (width, height) from the first JPEG SOF marker."""
    if len(data) < 4 or data[0] != 0xFF or data[1] != 0xD8:
        raise ValueError("scene.jpg is not a JPEG (missing SOI magic)")
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            raise ValueError(f"corrupt JPEG marker at offset {pos}")
        marker = data[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        seg_len = (data[pos + 2] << 8) | data[pos + 3]
        if seg_len < 2 or pos + 2 + seg_len > len(data):
            raise ValueError("truncated JPEG segment")
        if marker in (0xC0, 0xC1, 0xC2):
            height = (data[pos + 5] << 8) | data[pos + 6]
            width = (data[pos + 7] << 8) | data[pos + 8]
            return width, height
        if marker == 0xDA:
            break
        pos += 2 + seg_len
    raise ValueError("no JPEG start-of-frame marker found")


def main():
    with open(SOURCE, "rb") as handle:
        data = handle.read()
    if len(data) > MAX_BYTES:
        raise ValueError(f"scene.jpg is {len(data)} bytes, over the 1 MiB cap")
    width, height = jpeg_dimensions(data)
    if (width, height) != (WANT_WIDTH, WANT_HEIGHT):
        raise ValueError(f"scene.jpg is {width}x{height}, want 1024x1024")
    dest = os.environ.get("OUTPUT_PATH", "/output/entry.png")
    parent = os.path.dirname(dest)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dest, "wb") as handle:
        handle.write(data)
    print(f"wrote {dest}: {len(data)} bytes, {width}x{height} JPEG")


if __name__ == "__main__":
    main()
