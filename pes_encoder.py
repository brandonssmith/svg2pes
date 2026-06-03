"""
Brother PES (version 1) embroidery file encoder.

Writes .pes files from a list of stitches and thread information, following
the Brother PES v1 binary format specification.

Binary format overview:
  - PES Header (22 bytes)
  - CEmbOne section (embroidery metadata + bounds)
  - CSewSeg section (stitch blocks + thread list)
  - PEC section (offset at header) containing label, thumbnails, thread table,
    and run-length compressed stitch list

All multi-byte integers are little-endian.
"""

from __future__ import annotations

import struct
import math
from typing import List, Tuple, Optional

# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------

# Brother standard PES palette: (r, g, b) for indices 1-40
PALETTE: List[Tuple[int, int, int]] = [
    (255,   0,   0),   # 1  Red
    (  0, 255,   0),   # 2  Green
    (  0,   0, 255),   # 3  Blue
    (255, 255,   0),   # 4  Yellow
    (255,   0, 255),   # 5  Magenta
    (  0, 255, 255),   # 6  Cyan
    (255, 128,   0),   # 7  Orange
    (255, 128, 128),   # 8  Pink
    (128,   0,   0),   # 9  Maroon
    (128, 255,   0),   # 10 Lime
    (128, 128,   0),   # 11 Olive
    (255,   0, 128),   # 12 Rose
    (  0, 128, 255),   # 13 Sky Blue
    (  0, 255, 128),   # 14 Mint
    (128,   0, 128),   # 15 Purple
    (128,   0, 255),   # 16 Indigo
    (  0, 128, 128),   # 17 Teal
    (  0,   0, 128),   # 18 Navy
    ( 64,   0,   0),   # 19 Dark Red
    (  0,  64,   0),   # 20 Dark Green
    (  0,   0,  64),   # 21 Dark Blue
    ( 64,  64,   0),   # 22 Dark Olive
    ( 64,   0,  64),   # 23 Dark Magenta
    (  0,  64,  64),   # 24 Dark Cyan
    (128,  64,   0),   # 25 Bronze
    ( 64, 128,   0),   # 26 Lime Green
    (  0, 128,  64),   # 27 Sea Green
    ( 64,   0, 128),   # 28 Plum
    (  0,  64, 128),   # 29 Steel Blue
    (128, 128,   0),   # 30 Gold
    (128,   0, 128),   # 31 Orchid (dup of 15)
    (  0, 128, 128),   # 32 Azure (dup of 17)
    (  0,   0,   0),   # 33 Black
    (128, 128, 128),   # 34 Gray
    (192, 192, 192),   # 35 Light Gray
    (255, 255, 255),   # 36 White
    (100, 100, 100),   # 37 Dark Gray
    (160,  80,   0),   # 38 Brown
    (255, 200,   0),   # 39 Amber
    (128,   0,  64),   # 40 Burgundy
]


def find_palette_index(r: int, g: int, b: int) -> int:
    """Find the nearest palette colour index (1-40) for an RGB colour.

    Uses squared Euclidean distance in RGB space to find the closest match.

    Args:
        r: Red component (0-255)
        g: Green component (0-255)
        b: Blue component (0-255)

    Returns:
        Palette index (1-40)
    """
    best_idx = 1
    best_dist = float("inf")
    for idx, (pr, pg, pb) in enumerate(PALETTE, 1):
        dr = r - pr
        dg = g - pg
        db = b - pb
        dist = dr * dr + dg * dg + db * db
        if dist < best_dist:
            best_dist = dist
            best_idx = idx
    return best_idx


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_str: str) -> Tuple[int, int, int]:
    """Convert a hex colour string (e.g. '#FF0000' or 'FF0000') to (r, g, b)."""
    h = hex_str.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _to_raw(mm: float) -> int:
    """Convert millimetres to raw units (1 raw = 0.1 mm)."""
    return round(mm * 10)


# ---------------------------------------------------------------------------
# Stitch / block helpers
# ---------------------------------------------------------------------------

# Stitch type codes
TYPE_NORMAL = 0
TYPE_JUMP = 1
TYPE_TRIM = 2
TYPE_STOP = 3


class _Stitch:
    """Internal stitch representation used during building.

    Attributes:
        x_raw:  X coordinate in raw units (mm * 10)
        y_raw:  Y coordinate in raw units (mm * 10)
        thread_idx: Palette index (1-40) for this stitch
        type_:  Stitch type (0=normal, 1=jump, 2=trim, 3=stop)
    """
    __slots__ = ("x_raw", "y_raw", "thread_idx", "type")

    def __init__(self, x_raw: int, y_raw: int, thread_idx: int, type_: int = TYPE_NORMAL) -> None:
        self.x_raw = x_raw
        self.y_raw = y_raw
        self.thread_idx = thread_idx
        self.type: int = type_


def _group_into_blocks(stitches: List[_Stitch]) -> List[Tuple[int, List[_Stitch]]]:
    """Group consecutive stitches into blocks of (type, thread_idx).

    When the thread changes between consecutive stitches a JUMP stitch is
    inserted so the machine knows where to move the needle between colours.

    Each block's stitches share the same type and thread index.  JUMP blocks
    are single-stitch blocks bridging thread changes.

    Args:
        stitches: Ordered list of raw stitches.

    Returns:
        List of (block_type, [stitches]) where *block_type* is the stitch
        type for the block (typically TYPE_NORMAL or TYPE_JUMP).
    """
    if not stitches:
        return []

    blocks: List[Tuple[int, List[_Stitch]]] = []
    current_type = TYPE_NORMAL
    current_thread = stitches[0].thread_idx
    current_block: List[_Stitch] = [stitches[0]]

    for s in stitches[1:]:
        # A normal stitch extends the current block only if thread matches
        if s.type == TYPE_NORMAL and s.thread_idx == current_thread:
            current_block.append(s)
        else:
            # Thread or type changed — emit current block + jump bridge

            # 1) Finalise current block
            blocks.append((current_type, list(current_block)))

            # 2) Insert a JUMP stitch at the last position of the previous block
            jump = _Stitch(
                x_raw=current_block[-1].x_raw,
                y_raw=current_block[-1].y_raw,
                thread_idx=current_thread,
                type_=TYPE_JUMP,
            )
            blocks.append((TYPE_JUMP, [jump]))

            # 3) Start new block with the incoming stitch
            current_block = [s]
            current_type = TYPE_NORMAL if s.type == TYPE_NORMAL else s.type
            current_thread = s.thread_idx

    # Finalise last block
    blocks.append((current_type, list(current_block)))
    return blocks


# ---------------------------------------------------------------------------
# PEC stitch encoding (run-length compressed deltas)
# ---------------------------------------------------------------------------

def _encode_delta_x(dx: int, flags: int = 0) -> bytes:
    """Encode a single X delta value (with optional flags).

    If ``abs(dx) <= 63`` the value fits in 1 byte (low 7 bits).  Otherwise it
    is encoded in 2 bytes with bit 7 of the high byte set to 0x80.

    Args:
        dx: Delta in raw units.
        flags: Extra flags (e.g. TYPE_JUMP | 0x10).

    Returns:
        Bytes for the X delta (1 or 2 bytes).
    """
    if abs(dx) <= 63:
        return struct.pack("<B", (dx & 0x7F) | flags)
    else:
        lo = dx & 0xFF
        hi = ((dx >> 8) & 0xFF) | 0x80
        return struct.pack("<BB", hi | flags, lo)


def _encode_delta_y(dy: int) -> bytes:
    """Encode a single Y delta value (no type flags).

    Same 1-byte / 2-byte scheme as X.

    Args:
        dy: Delta in raw units.

    Returns:
        Bytes for the Y delta (1 or 2 bytes).
    """
    if abs(dy) <= 63:
        return struct.pack("<B", dy & 0x7F)
    else:
        lo = dy & 0xFF
        hi = ((dy >> 8) & 0xFF) | 0x80
        return struct.pack("<BB", hi, lo)


def _encode_pec_stitch_list(
    blocks: List[Tuple[int, List[_Stitch]]],
    min_x: int,
    min_y: int,
) -> bytes:
    """Build the PEC stitch list from pre-grouped blocks.

    The PEC stitch list uses **relative deltas** from the previous position.
    The first stitch is relative to ``(min_x, min_y)``.  Between thread regions
    a STOP marker is emitted: the machine jumps to the next thread's first
    stitch position and then sees ``0xB0FE`` followed by a stop counter byte.

    The whole list ends with the ``0xFF`` end marker.

    Args:
        blocks: Pre-grouped ``(type, stitches)`` blocks.
        min_x: Design minimum X in raw units.
        min_y: Design minimum Y in raw units.

    Returns:
        Raw bytes of the PEC stitch list.
    """
    out = bytearray()
    prev_x = min_x
    prev_y = min_y
    stop_counter = 0  # incremented per STOP marker in the file

    for bi, (block_type, block_stitches) in enumerate(blocks):
        for si, s in enumerate(block_stitches):
            # Compute delta from previous position
            dx = s.x_raw - prev_x
            dy = s.y_raw - prev_y

            if block_type == TYPE_JUMP:
                # Jump stitch: bit 4 (0x10) set in X
                out.extend(_encode_delta_x(dx, flags=0x10))
            elif block_type == TYPE_TRIM:
                # Trim stitch: bit 5 (0x20) set in X
                out.extend(_encode_delta_x(dx, flags=0x20))
            else:
                # Normal stitch: no flags
                out.extend(_encode_delta_x(dx, flags=0))

            out.extend(_encode_delta_y(dy))
            prev_x = s.x_raw
            prev_y = s.y_raw

            # If this is the last stitch in the block, check whether the next
            # block has a different thread.  If so, emit a STOP sequence.
            if si == len(block_stitches) - 1 and bi + 1 < len(blocks):
                next_block_type, next_stitches = blocks[bi + 1]
                next_thread = next_stitches[0].thread_idx
                current_thread = s.thread_idx

                if next_thread != current_thread:
                    # Jump to the first stitch of the next thread region
                    counter_x = next_stitches[0].x_raw
                    counter_y = next_stitches[0].y_raw

                    cdx = counter_x - prev_x
                    cdy = counter_y - prev_y
                    out.extend(_encode_delta_x(cdx, flags=0x10))
                    out.extend(_encode_delta_y(cdy))

                    # STOP marker: X=0xB0, Y=0xFE, stop counter
                    stop_counter += 1
                    out.extend(struct.pack("<BB", 0xB0, 0xFE))
                    out.append(stop_counter & 0xFF)

                    prev_x = counter_x
                    prev_y = counter_y

    # End marker
    out.append(0xFF)
    return bytes(out)


# ---------------------------------------------------------------------------
# Thumbnail generation
# ---------------------------------------------------------------------------

def _build_thumbnail(
    stitches: List[_Stitch],
    min_x: int,
    min_y: int,
    max_x: int,
    max_y: int,
    include_only_thread: Optional[int] = None,
) -> bytes:
    """Build a single 48×38 pixel thumbnail bitmap.

    The bitmap is 6 bytes per row (48 bits) × 38 rows = 228 bytes.
    A decorative frame border is drawn around the edges, then the design
    stitches are scaled into the bitmap.

    Y coordinates are flipped so that higher raw-y maps to lower bitmap rows
    (standard embroidery convention).

    Args:
        stitches: Stitch list (optionally filtered by *include_only_thread*).
        min_x: Design min X (raw).
        min_y: Design min Y (raw).
        max_x: Design max X (raw).
        max_y: Design max Y (raw).
        include_only_thread: If given, only plot stitches with this palette
            index; otherwise plot all stitches.

    Returns:
        228 bytes of bitmap data (row-major, MSB-first bits).
    """
    width_px = 48
    height_px = 38
    cols = width_px // 8  # 6 bytes per row
    rows = height_px
    bitmap = bytearray(rows * cols)  # initialised to 0

    def _set_pixel(x: int, y: int) -> None:
        """Set pixel at (x, y) on the bitmap (MSB-first)."""
        if 0 <= x < cols and 0 <= y < rows:
            bitmap[y * cols + x] |= (0x80 >> (x % 8))

    # --- Decorative frame border ---
    # Top and bottom rows
    for bx in range(cols):
        _set_pixel(bx, 0)
        _set_pixel(bx, rows - 1)
    # Left and right columns
    for by in range(rows):
        _set_pixel(0, by)
        _set_pixel(cols - 1, by)

    # Corner decorations (small filled rectangles at each corner)
    corner_size = cols // 6
    for dx in range(corner_size):
        _set_pixel(dx, 0)
        _set_pixel(cols - 1 - dx, 0)
        _set_pixel(dx, rows - 1)
        _set_pixel(cols - 1 - dx, rows - 1)
        _set_pixel(0, dx)
        _set_pixel(0, rows - 1 - dx)
        _set_pixel(cols - 1, dx)
        _set_pixel(cols - 1, rows - 1 - dx)

    if not stitches:
        return bytes(bitmap)

    # --- Scale design into bitmap ---
    design_w = max(max_x - min_x, 1)
    design_h = max(max_y - min_y, 1)

    # Available inner area (leave 2-pixel margin)
    avail_w = cols * 8 - 2 * 2  # 48 - 4 = 44
    avail_h = rows - 2 * 2  # 38 - 4 = 34
    margin = 2

    # Normalised position → bitmap pixel
    for s in stitches:
        if include_only_thread is not None and s.thread_idx != include_only_thread:
            continue

        nx = ((s.x_raw - min_x) / design_w) * avail_w + margin
        ny = 1.0 - ((s.y_raw - min_y) / design_h)  # flip Y
        ny = ny * avail_h + margin
        px = max(0, min(cols - 1, int(round(nx))))
        py = max(0, min(rows - 1, int(round(ny))))
        _set_pixel(px, py)

    return bytes(bitmap)


# ---------------------------------------------------------------------------
# CEmbOne section
# ---------------------------------------------------------------------------

def _build_cembone(
    min_x: int,
    min_y: int,
    max_x: int,
    max_y: int,
    width_mm: float,
    height_mm: float,
    block_count: int,
) -> bytes:
    """Build the CEmbOne section: struct tag + metadata + data.

    CEmbOne carries bounding boxes, an affine transform matrix, version info,
    design dimensions, and the stitch-block count.

    Args:
        min_x: Minimum X in raw units.
        min_y: Minimum Y in raw units.
        max_x: Maximum X in raw units.
        max_y: Maximum Y in raw units.
        width_mm: Design width in mm.
        height_mm: Design height in mm.
        block_count: Number of stitch blocks.

    Returns:
        ``b"CEmbOne"`` + tag length + data payload.
    """
    buf = bytearray()

    # Struct tag and length
    buf.extend(b"CEmbOne")
    buf.append(7)  # tag length

    # Bounding boxes — first set: min_x, min_y, max_x, max_y
    _i16(buf, min_x)
    _i16(buf, min_y)
    _i16(buf, max_x)
    _i16(buf, max_y)

    # Duplicate bounding boxes (second set)
    _i16(buf, min_x)
    _i16(buf, min_y)
    _i16(buf, max_x)
    _i16(buf, max_y)

    # Affine transform matrix (6 × f32 LE, row-major)
    # Row 0: 1, 0
    # Row 1: 0, 1
    # Row 2: tx*10, ty*10   (translation = min coordinate in mm)
    tx = min_x / 10.0
    ty = min_y / 10.0
    buf.extend(struct.pack("<ffffff", 1.0, 0.0, 0.0, 1.0, tx * 10.0, ty * 10.0))

    # Version
    _u16(buf, 1)

    # Translation in pixels
    _i16(buf, 0)
    _i16(buf, 0)

    # Width and height in raw units
    _u16(buf, max_x - min_x)
    _u16(buf, max_y - min_y)

    # Unknown padding
    buf.extend(b"\x00" * 8)

    # Block count
    _u16(buf, block_count)

    # Terminators
    _u16(buf, 0xFFFF)
    _u16(buf, 0x0000)

    return bytes(buf)


# ---------------------------------------------------------------------------
# CSewSeg section
# ---------------------------------------------------------------------------

def _build_csewseg(
    blocks: List[Tuple[int, List[_Stitch]]],
    thread_palette_indices: List[int],
) -> bytes:
    """Build the CSewSeg section: struct tag + stitch list + thread list.

    Args:
        blocks: Pre-grouped ``(type, stitches)`` blocks.
        thread_palette_indices: Palette index (1-40) for each thread region
            in order of first appearance.

    Returns:
        ``b"CSewSeg"`` + tag length + data payload.
    """
    buf = bytearray()

    # Struct tag and length
    buf.extend(b"CSewSeg")
    buf.append(7)

    # Stitch list — one block header per block
    for block_type, block_stitches in blocks:
        thread_idx = block_stitches[0].thread_idx  # 1-based palette index
        _u16(buf, block_type)
        _u16(buf, thread_idx)
        _u16(buf, len(block_stitches))

    # Thread list
    num_changes = len(thread_palette_indices)
    _u16(buf, num_changes)

    for i, pal_idx in enumerate(thread_palette_indices):
        _u16(buf, i)   # block index
        _u16(buf, pal_idx)  # palette index (1-40)

    # Terminators
    _u16(buf, 0x0000)
    _u16(buf, 0x0000)

    return bytes(buf)


# ---------------------------------------------------------------------------
# PEC section
# ---------------------------------------------------------------------------

PEC_LABEL = b"LA:                \r            "
# The label is 32 bytes of printable space-fill, then 2 bytes u16 LE = 0x00FF
# Total label structure: 32 + 2 = 34 bytes


def _build_pec_section(
    blocks: List[Tuple[int, List[_Stitch]]],
    all_stitches: List[_Stitch],
    min_x: int,
    min_y: int,
    max_x: int,
    max_y: int,
    palette_indices: List[int],
) -> bytes:
    """Build the complete PEC section.

    Layout:
        PEC Label       34 bytes
        Thumbnail size   2 bytes  (u8=6, u8=38)
        Thread table   ~463 bytes
        Offset entries   8 bytes
        Stitch list      variable (run-length encoded)
        Thumbnail 0     228 bytes  (all stitches)
        Thumbnail N     228 bytes  (one per thread, if N > 0)

    Args:
        blocks: Pre-grouped ``(type, stitches)`` blocks.
        all_stitches: All stitches (for full thumbnail).
        min_x: Design min X (raw).
        min_y: Design min Y (raw).
        max_x: Design max X (raw).
        max_y: Design max Y (raw).
        palette_indices: Palette indices (1-based) for each thread region.

    Returns:
        Complete PEC section bytes.
    """
    out = bytearray()

    # --- PEC Label ---
    # 32 bytes of label text (spaces + "LA:") + 2 bytes u16 LE = 0x00FF
    label = b"LA:" + b" " * 29 + b"\r" + b" " * 1 + b"\r" + b" " * 8 + b"\r" + b" " * 14
    # Pad to exactly 32
    label = label[:32]
    out.extend(label)
    out.extend(struct.pack("<H", 0x00FF))

    # --- Thumbnail size ---
    out.append(6)   # width / 8
    out.append(38)  # height

    # --- PEC Thread table (480 bytes total: 12 + 1 + N + pad to 463 + 8 + 8) ---
    # 12 bytes padding (0x20 = space)
    out.extend(b" " * 12)

    thread_count = len(palette_indices)
    out.append(thread_count - 1)  # thread_count - 1

    for idx in palette_indices:
        out.append(idx & 0xFF)

    # Fill to 463 with 0x20
    while len(out) < 463:
        out.append(0x20)

    # --- Offset entries for thumbnails / stitch list ---
    # u16=0 + u16=228 (thumbnail size) + u16=0x3100 + u16=0xF0FF
    out.extend(struct.pack("<HHHH", 0, 228, 0x3100, 0xF0FF))

    # --- PEC Stitch list (run-length compressed deltas) ---
    stitch_data = _encode_pec_stitch_list(blocks, min_x, min_y)
    out.extend(stitch_data)

    # --- Thumbnail 0: all stitches ---
    thumb0 = _build_thumbnail(all_stitches, min_x, min_y, max_x, max_y)
    out.extend(thumb0)

    # --- One thumbnail per thread (stitches of that thread only) ---
    for pal_idx in palette_indices:
        thread_stitches = [s for s in all_stitches if s.thread_idx == pal_idx]
        thumb = _build_thumbnail(
            thread_stitches, min_x, min_y, max_x, max_y,
            include_only_thread=pal_idx,
        )
        out.extend(thumb)

    return bytes(out)


# ---------------------------------------------------------------------------
# Low-level write helpers (no return value)
# ---------------------------------------------------------------------------

def _u16(buf: bytearray, val: int) -> None:
    buf.extend(struct.pack("<H", val & 0xFFFF))


def _i16(buf: bytearray, val: int) -> None:
    buf.extend(struct.pack("<h", val & 0xFFFF))


def _i32(buf: bytearray, val: int) -> None:
    buf.extend(struct.pack("<i", val & 0xFFFFFFFF))


# ---------------------------------------------------------------------------
# Stitches
# ---------------------------------------------------------------------------

class Stitches:
    """Container for embroidery stitch data.

    Each stitch is a tuple ``(x_mm, y_mm, color_hex)`` where *color_hex* is a
    hex colour string like ``"#FF0000"`` or ``"FF0000"``.

    Path interpolation spreads connected points evenly at the given step
    interval (default 0.5 mm), producing individual stitch entries for the
    encoder.

    Attributes:
        points: List of ``(x_mm, y_mm, color_hex)`` tuples.
    """

    def __init__(self) -> None:
        self.points: List[Tuple[float, float, str]] = []

    def add_path(
        self,
        points: List[Tuple[float, float]],
        color_hex: str,
        step_mm: float = 0.5,
    ) -> None:
        """Add a polyline to the stitch list.

        Segments are split into individual stitches spaced *step_mm* apart.
        A minimum of one stitch is emitted per segment regardless of length.

        Args:
            points: List of ``(x_mm, y_mm)`` endpoints defining the path.
            color_hex: Hex colour string for all stitches on this path.
            step_mm: Distance between consecutive stitches (default 0.5 mm).
        """
        for i in range(len(points) - 1):
            p0 = points[i]
            p1 = points[i + 1]
            dx = p1[0] - p0[0]
            dy = p1[1] - p0[1]
            length = math.sqrt(dx * dx + dy * dy)
            steps = max(1, int(length / step_mm))
            for s in range(steps):
                t = s / steps
                self.points.append((p0[0] + dx * t, p0[1] + dy * t, color_hex))


# ---------------------------------------------------------------------------
# PES
# ---------------------------------------------------------------------------

class PES:
    """Brother PES (v1) file writer.

    Call :meth:`build` with a :class:`Stitches` instance to process the
    stitch data, map colours to the PES palette, and write the binary file.

    Example::

        s = Stitches()
        s.add_path([(0, 0), (5, 5)], "#FF0000", step_mm=0.5)
        p = PES("output.pes")
        p.build(s)

    Args:
        filename: Path for the output ``.pes`` file.
        width_mm: Embroidery area width in mm (default 130).
        height_mm: Embroidery area height in mm (default 180).
    """

    def __init__(self, filename: str, width_mm: float = 130.0, height_mm: float = 180.0) -> None:
        self.filename = filename
        self.width_mm = width_mm
        self.height_mm = height_mm

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build(self, stitches: Stitches) -> None:
        """Process *stitches* and write the PES file.

        Steps performed:
            1. Convert all stitch coordinates to raw units.
            2. Map each colour to the nearest palette index (1-40).
            3. Compute design bounds.
            4. Group stitches into type+thread blocks (inserting JUMP bridges).
            5. Build CEmbOne, CSewSeg, and PEC sections.
            6. Write the complete file.

        Args:
            stitches: :class:`Stitches` instance.

        Raises:
            ValueError: If no stitches are supplied.
        """
        src = stitches.points
        if not src:
            raise ValueError("No stitches to encode")

        # --- Step 1: Convert to raw coordinates and assign thread indices ---
        raw_points: List[_Stitch] = []
        seen_colors: set = set()
        color_to_palette: dict = {}

        for x_mm, y_mm, hex_str in src:
            r, g, b = _hex_to_rgb(hex_str)
            if (r, g, b) not in seen_colors:
                seen_colors.add((r, g, b))
                palette_idx = find_palette_index(r, g, b)
                color_to_palette[(r, g, b)] = palette_idx

            raw_x = _to_raw(x_mm)
            raw_y = _to_raw(y_mm)
            palette_idx = color_to_palette[(r, g, b)]
            raw_points.append(_Stitch(raw_x, raw_y, palette_idx))

        # --- Step 2: Compute bounds ---
        min_x = min(s.x_raw for s in raw_points)
        min_y = min(s.y_raw for s in raw_points)
        max_x = max(s.x_raw for s in raw_points)
        max_y = max(s.y_raw for s in raw_points)

        # --- Step 3: Group into blocks ---
        blocks = _group_into_blocks(raw_points)

        # --- Step 4: Determine thread order and palette indices ---
        thread_order: List[int] = []
        seen_threads: set = set()
        for _, block_stitches in blocks:
            t = block_stitches[0].thread_idx
            if t not in seen_threads:
                thread_order.append(t)
                seen_threads.add(t)

        # --- Step 5: Build CEmbOne ---
        cembone_data = _build_cembone(
            min_x, min_y, max_x, max_y,
            self.width_mm, self.height_mm,
            len(blocks),
        )

        # --- Step 6: Build CSewSeg ---
        csewseg_data = _build_csewseg(blocks, thread_order)

        # --- Step 7: Build PEC section ---
        pec_data = _build_pec_section(
            blocks, raw_points,
            min_x, min_y, max_x, max_y,
            thread_order,
        )

        # --- Step 8: Compute PEC offset and assemble file ---
        # PEC section starts after: 22-byte header + CEmbOne + CSewSeg
        pec_offset = 22 + len(cembone_data) + len(csewseg_data)

        # PES Header (22 bytes)
        header = bytearray()
        header.extend(b"#PES0001")        # magic (8 bytes)
        _i32(header, pec_offset)          # PEC offset (4 bytes)
        header.extend(struct.pack("<H", 0x0000))  # 2 bytes
        header.extend(struct.pack("<H", 0x0001))  # 2 bytes
        header.extend(struct.pack("<H", 0x0001))  # 2 bytes
        header.extend(struct.pack("<H", 0xFFFF))  # 2 bytes
        header.extend(struct.pack("<H", 0x0000))  # 2 bytes
        assert len(header) == 22, f"Header should be 22 bytes, got {len(header)}"

        # Assemble
        file_data = bytearray()
        file_data.extend(header)
        file_data.extend(cembone_data)
        file_data.extend(csewseg_data)
        file_data.extend(pec_data)

        # --- Step 9: Write file ---
        with open(self.filename, "wb") as f:
            f.write(file_data)

        # --- Report ---
        print(f"PES file written: {self.filename}")
        print(f"  Stitches: {len(raw_points)}")
        print(f"  Blocks: {len(blocks)}")
        print(f"  Threads: {len(thread_order)} ({', '.join(f'#{i}' for i in thread_order)})")
        print(f"  Bounds: ({min_x / 10:.1f}, {min_y / 10:.1f}) to "
              f"({max_x / 10:.1f}, {max_y / 10:.1f}) mm")


# ---------------------------------------------------------------------------
# __main__ — test
# ---------------------------------------------------------------------------

def _star_points(
    cx: float, cy: float, outer_r: float, inner_r: float,
    points: int = 5,
) -> List[Tuple[float, float]]:
    """Generate star polygon vertices (outer/inner alternating).

    Args:
        cx: Center X.
        cy: Center Y.
        outer_r: Outer radius.
        inner_r: Inner radius.
        points: Number of star points.

    Returns:
        List of (x, y) including the closing vertex.
    """
    verts: List[Tuple[float, float]] = []
    for i in range(points * 2):
        angle = math.pi / 2 - (i * math.pi / points)
        r = outer_r if i % 2 == 0 else inner_r
        x = cx + r * math.cos(angle)
        y = cy + r * math.sin(angle)
        verts.append((x, y))
    # Close the star
    verts.append(verts[0])
    return verts


if __name__ == "__main__":
    print("=" * 60)
    print("PES Encoder Test — Star Embroidery")
    print("=" * 60)

    s = Stitches()

    # Outer star outline in red
    star_outer = _star_points(cx=6.5, cy=9.0, outer_r=5.0, inner_r=2.2, points=5)
    s.add_path(star_outer, "#FF0000", step_mm=0.5)

    # Inner star outline in gold
    star_inner = _star_points(cx=6.5, cy=9.0, outer_r=2.2, inner_r=0.8, points=5)
    s.add_path(star_inner, "#FFCC00", step_mm=0.5)

    # Fill circle in white
    n = 60
    circle_points = []
    for i in range(n + 1):
        angle = 2 * math.pi * i / n
        circle_points.append((6.5 + 1.5 * math.cos(angle),
                              9.0 + 1.5 * math.sin(angle)))
    s.add_path(circle_points, "#FFFFFF", step_mm=0.5)

    print(f"\nTotal stitches: {len(s.points)}")
    print(f"Unique colours: {len(set(p[2] for p in s.points))}")

    # Show palette mappings
    seen: set = set()
    for _, _, hex_str in s.points:
        if hex_str not in seen:
            seen.add(hex_str)
            r, g, b = _hex_to_rgb(hex_str)
            idx = find_palette_index(r, g, b)
            print(f"  {hex_str}  (R={r:3d}, G={g:3d}, B={b:3d}) -> palette #{idx}")

    print()

    # Build PES file
    pes = PES("test_star.pes", width_mm=15.0, height_mm=18.0)
    pes.build(s)

    # Verify file
    import os
    size = os.path.getsize("test_star.pes")
    print(f"\nFile size: {size} bytes")

    # Quick validation: read back header
    with open("test_star.pes", "rb") as f:
        magic = f.read(8)
        pec_off = struct.unpack("<i", f.read(4))[0]
        print(f"Magic: {magic}")
        print(f"PEC offset: {pec_off}")
        assert magic == b"#PES0001", "Bad magic!"
        print("Header OK.")

    print("\nDone!")


# ---------------------------------------------------------------------------
# Shared encoding pipeline (no file I/O)
# ---------------------------------------------------------------------------

def _assemble_pes(
    src: List[Tuple[float, float, str]],
    width_mm: float,
    height_mm: float,
) -> bytes:
    """Encode stitch data into PES v1 binary bytes.

    This is the core encoding pipeline shared by :class:`PESEncoder` and
    :class:`PES`.  It accepts a list of ``(x_mm, y_mm, hex_colour)`` tuples
    and returns the raw PES file bytes.

    Args:
        src: List of ``(x_mm, y_mm, hex_colour)`` tuples.
        width_mm: Embroidery area width in mm.
        height_mm: Embroidery area height in mm.

    Returns:
        Raw PES file bytes.

    Raises:
        ValueError: If *src* is empty.
    """
    if not src:
        raise ValueError("No stitches to encode")

    # --- Step 1: Convert to raw coordinates and assign thread indices ---
    raw_points: List[_Stitch] = []
    seen_colors: set = set()
    color_to_palette: dict = {}

    for x_mm, y_mm, hex_str in src:
        r, g, b = _hex_to_rgb(hex_str)
        if (r, g, b) not in seen_colors:
            seen_colors.add((r, g, b))
            palette_idx = find_palette_index(r, g, b)
            color_to_palette[(r, g, b)] = palette_idx

        raw_x = _to_raw(x_mm)
        raw_y = _to_raw(y_mm)
        palette_idx = color_to_palette[(r, g, b)]
        raw_points.append(_Stitch(raw_x, raw_y, palette_idx))

    # --- Step 2: Compute bounds ---
    min_x = min(s.x_raw for s in raw_points)
    min_y = min(s.y_raw for s in raw_points)
    max_x = max(s.x_raw for s in raw_points)
    max_y = max(s.y_raw for s in raw_points)

    # --- Step 3: Group into blocks ---
    blocks = _group_into_blocks(raw_points)

    # --- Step 4: Determine thread order ---
    thread_order: List[int] = []
    seen_threads: set = set()
    for _, block_stitches in blocks:
        t = block_stitches[0].thread_idx
        if t not in seen_threads:
            thread_order.append(t)
            seen_threads.add(t)

    # --- Step 5: Build CEmbOne ---
    cembone_data = _build_cembone(
        min_x, min_y, max_x, max_y,
        width_mm, height_mm,
        len(blocks),
    )

    # --- Step 6: Build CSewSeg ---
    csewseg_data = _build_csewseg(blocks, thread_order)

    # --- Step 7: Build PEC section ---
    pec_data = _build_pec_section(
        blocks, raw_points,
        min_x, min_y, max_x, max_y,
        thread_order,
    )

    # --- Step 8: Compute PEC offset and assemble file ---
    pec_offset = 22 + len(cembone_data) + len(csewseg_data)

    header = bytearray()
    header.extend(b"#PES0001")
    _i32(header, pec_offset)
    header.extend(struct.pack("<H", 0x0000))
    header.extend(struct.pack("<H", 0x0001))
    header.extend(struct.pack("<H", 0x0001))
    header.extend(struct.pack("<H", 0xFFFF))
    header.extend(struct.pack("<H", 0x0000))
    assert len(header) == 22, f"Header should be 22 bytes, got {len(header)}"

    file_data = bytearray()
    file_data.extend(header)
    file_data.extend(cembone_data)
    file_data.extend(csewseg_data)
    file_data.extend(pec_data)

    return bytes(file_data)


# ---------------------------------------------------------------------------
# PESEncoder — convenience wrapper for GUI / CLI integration
# ---------------------------------------------------------------------------

# Re-export PEC_PALETTE so the GUI can use it when pes_encoder modules are not
# available (the GUI defines its own fallback palette, but this is for when
# the proper module IS loaded).
PEC_PALETTE = PALETTE  # alias for import compatibility


class PESEncoder:
    """High-level encoder that accepts stitch dicts and writes a PES file.

    Accepts stitches as a list of dicts:
        {"x": x_mm, "y": y_mm, "color": (r, g, b, pec_index), ...}
    where pec_index is the 0-based PES_PALETTE index.
    """

    def __init__(self, width_mm: float = 130.0, height_mm: float = 180.0):
        self.width_mm = width_mm
        self.height_mm = height_mm

    def encode(self, stitches):
        """
        Encode a list of stitch dicts or tuples into PES v1 binary bytes.

        Accepts either:
          - list of dicts: {"x": x_mm, "y": y_mm, "color": (r, g, b)}
          - list of tuples: (x_mm, y_mm, (r, g, b))

        Returns the raw PES file bytes.
        """
        pts: list[tuple[float, float, str]] = []
        for s in stitches:
            if isinstance(s, dict):
                x = float(s["x"])
                y = float(s["y"])
                color = s["color"]
            else:
                x, y = float(s[0]), float(s[1])
                color = s[2] if len(s) > 2 else (0, 0, 0)
            r, g, b = color[0], color[1], color[2]
            hex_str = f"#{r:02x}{g:02x}{b:02x}"
            pts.append((x, y, hex_str))

        return _assemble_pes(pts, width_mm=self.width_mm, height_mm=self.height_mm)
