#!/usr/bin/env python3
"""Deliver the finished guilty-dog scene to the expected output path.

The artwork itself ships beside this program as ``scene.jpg``.  This small
program has one job: prove that the shipped file really is the square JPEG
the entry promises, and only then copy its bytes, unchanged, to the output
location.  Keeping validation and delivery together means a truncated,
oversized, or wrongly sized image can never silently become the entry.

The destination defaults to ``/output/entry.png``.  For a local smoke test,
set the ``OUTPUT_PATH`` environment variable to a writable path instead;
the source image and every validation rule stay exactly the same.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path


# The entry promises one square picture, so both edges have the same size.
EXPECTED_WIDTH = 1024
EXPECTED_HEIGHT = 1024

# One mebibyte is the largest payload this entry is allowed to ship.
MAXIMUM_BYTES = 1024 * 1024

# Every JPEG stream opens with the Start Of Image marker, FF D8, and the
# first real segment after it begins with another FF marker prefix.
JPEG_OPENING = b"\xff\xd8\xff"

# A complete JPEG stream closes with the End Of Image marker, FF D9.
JPEG_CLOSING = b"\xff\xd9"

# Start Of Frame markers carry the picture dimensions.  The C0-CF family
# contains three markers that are not frames (C4, C8 and CC), so those are
# deliberately left out of this set.
FRAME_MARKERS = frozenset(
    {
        0xC0,
        0xC1,
        0xC2,
        0xC3,
        0xC5,
        0xC6,
        0xC7,
        0xC9,
        0xCA,
        0xCB,
        0xCD,
        0xCE,
        0xCF,
    }
)

# Markers with no length field and no payload: the temporary marker, the
# restart markers, Start Of Image, and End Of Image.
STANDALONE_MARKERS = frozenset({0x01, 0xD8, 0xD9} | set(range(0xD0, 0xD8)))


class SceneProblem(RuntimeError):
    """Raised when the shipped scene is missing or fails a promise."""


def scene_location() -> Path:
    """Return where the shipped scene should live.

    The image travels with this file, so it is looked for beside the
    program first.  The current directory is a fallback for runners that
    copy the program somewhere else but keep the scene in the workdir.
    """

    beside_program = Path(__file__).resolve().parent / "scene.jpg"
    if beside_program.is_file():
        return beside_program
    return Path.cwd() / "scene.jpg"


def destination() -> Path:
    """Return the output path, honoring the OUTPUT_PATH override."""

    override = os.environ.get("OUTPUT_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    return Path("/output/entry.png")


def read_scene(path: Path) -> bytes:
    """Read the scene bytes, refusing anything outside the size budget."""

    if not path.is_file():
        raise SceneProblem(f"shipped scene is missing: {path}")

    size = path.stat().st_size
    if size == 0:
        raise SceneProblem(f"shipped scene is empty: {path}")
    if size > MAXIMUM_BYTES:
        raise SceneProblem(
            f"shipped scene is {size} bytes, over the "
            f"{MAXIMUM_BYTES}-byte (1 MiB) limit: {path}"
        )

    payload = path.read_bytes()

    # Re-check after reading: the file could have changed under us, and
    # the bytes in memory are the ones that would actually be delivered.
    if len(payload) != size:
        raise SceneProblem(
            f"scene changed while reading ({size} bytes on disk, "
            f"{len(payload)} bytes read): {path}"
        )
    if len(payload) > MAXIMUM_BYTES:
        raise SceneProblem(
            f"shipped scene grew past the 1 MiB limit while reading: {path}"
        )
    return payload


def check_jpeg_framing(payload: bytes) -> None:
    """Confirm the payload is framed as a JPEG stream, end to end."""

    if len(payload) < len(JPEG_OPENING) + len(JPEG_CLOSING):
        raise SceneProblem("scene is far too short to be a JPEG picture")
    if not payload.startswith(JPEG_OPENING):
        opening = payload[:3].hex(" ")
        raise SceneProblem(
            f"scene does not start with JPEG magic ff d8 ff (found {opening})"
        )
    if not payload.endswith(JPEG_CLOSING):
        closing = payload[-2:].hex(" ")
        raise SceneProblem(
            f"scene does not end with the JPEG ff d9 marker (found {closing}); "
            "the file looks truncated"
        )


def jpeg_dimensions(payload: bytes) -> tuple[int, int]:
    """Walk the JPEG segments and return (width, height) from the frame.

    Segments after the opening marker are laid out as FF, one marker byte,
    a two-byte big-endian length that counts its own two bytes, and then
    the segment body.  A Start Of Frame body starts with the sample
    precision, then height, then width, each dimension taking two bytes.
    Compressed scan data is never entered: the frame header always comes
    before the scan, so finding it ends the walk.
    """

    cursor = 2  # Skip the opening FF D8; segments follow from here.
    total = len(payload)

    while cursor < total:
        # Each segment begins with FF; encoders may pad with extra FFs.
        if payload[cursor] != 0xFF:
            raise SceneProblem(
                f"expected a JPEG marker at byte {cursor}, "
                f"found {payload[cursor]:02x}"
            )
        while cursor < total and payload[cursor] == 0xFF:
            cursor += 1
        if cursor >= total:
            break

        marker = payload[cursor]
        cursor += 1

        # A stuffed zero byte belongs to scan data, not to a segment, and
        # the scan only starts after the frame we are looking for.
        if marker == 0x00:
            raise SceneProblem("hit compressed scan data before any frame header")

        if marker in STANDALONE_MARKERS:
            if marker == 0xD9:
                break
            continue

        # Every remaining marker introduces a length-prefixed segment.
        if cursor + 2 > total:
            raise SceneProblem(f"JPEG segment FF {marker:02X} is cut short")
        segment_length = int.from_bytes(payload[cursor : cursor + 2], "big")
        if segment_length < 2:
            raise SceneProblem(
                f"JPEG segment FF {marker:02X} claims an impossible "
                f"length of {segment_length}"
            )
        segment_end = cursor + segment_length
        if segment_end > total:
            raise SceneProblem(
                f"JPEG segment FF {marker:02X} runs past the end of the file"
            )

        if marker in FRAME_MARKERS:
            # Body: precision (1 byte), height (2), width (2), then the
            # component table, which this entry does not need to inspect.
            if segment_length < 7:
                raise SceneProblem("JPEG frame header is too short for dimensions")
            height = int.from_bytes(payload[cursor + 3 : cursor + 5], "big")
            width = int.from_bytes(payload[cursor + 5 : cursor + 7], "big")
            if width == 0 or height == 0:
                raise SceneProblem(
                    f"JPEG frame header reports a zero dimension: {width}x{height}"
                )
            return width, height

        if marker == 0xDA:
            raise SceneProblem("JPEG scan starts before any frame header")

        cursor = segment_end

    raise SceneProblem("no JPEG frame header found; dimensions are unknown")


def check_dimensions(width: int, height: int) -> None:
    """Insist on exactly the square size the entry promises."""

    if (width, height) != (EXPECTED_WIDTH, EXPECTED_HEIGHT):
        raise SceneProblem(
            f"scene is {width}x{height}, but this entry promises "
            f"{EXPECTED_WIDTH}x{EXPECTED_HEIGHT}"
        )


def guard_against_self_copy(source: Path, target: Path) -> None:
    """Refuse to deliver onto the shipped scene itself.

    A stray OUTPUT_PATH pointing back at ``scene.jpg`` would otherwise
    replace the one original copy with itself through the staging file,
    which is pointless at best and destructive if anything goes wrong
    midway.  Comparing resolved paths also catches spellings that reach
    the same file through ``.`` or a symlinked directory.
    """

    try:
        same_file = source.resolve() == target.resolve()
    except OSError:
        same_file = False
    if same_file:
        raise SceneProblem(
            f"output path {target} is the shipped scene itself; "
            "choose a different OUTPUT_PATH"
        )


def deliver(payload: bytes, target: Path) -> None:
    """Write the validated bytes to the destination, creating folders."""

    target.parent.mkdir(parents=True, exist_ok=True)

    # Write beside the target first, then rename, so an interrupted run
    # cannot leave a half-written picture at the real output path.
    staging = target.with_name(target.name + ".part")
    staging.write_bytes(payload)
    os.replace(staging, target)

    # Read the result back and compare digests: the delivered file, not
    # just the in-memory payload, has to be the validated scene.
    delivered = target.read_bytes()
    if len(delivered) != len(payload):
        raise SceneProblem(
            f"delivered {len(delivered)} bytes to {target}, "
            f"expected {len(payload)}"
        )
    if hashlib.sha256(delivered).digest() != hashlib.sha256(payload).digest():
        raise SceneProblem(f"delivered file at {target} does not match the scene")


def main() -> int:
    """Validate the shipped scene and copy it to the output path."""

    source = scene_location()
    target = destination()
    try:
        guard_against_self_copy(source, target)
        payload = read_scene(source)
        check_jpeg_framing(payload)
        width, height = jpeg_dimensions(payload)
        check_dimensions(width, height)
        deliver(payload, target)
    except SceneProblem as problem:
        print(f"error: {problem}", file=sys.stderr)
        return 1
    except OSError as problem:
        print(f"error: could not deliver the scene: {problem}", file=sys.stderr)
        return 1

    digest = hashlib.sha256(payload).hexdigest()
    print(
        f"wrote {target} ({len(payload)} bytes, {width}x{height} JPEG, "
        f"sha256 {digest})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
