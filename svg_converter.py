#!/usr/bin/env python3
"""
svg_converter.py – Convert SVG files to embroidery stitch data.

Parses SVG <path> elements, converts geometric primitives into a series of
stitches (short line segments), groups them by colour, and outputs
embroidery-ready data.

Dependencies (standard-library only, except Pillow which is used if present):
    - xml.etree.ElementTree   – SVG parsing
    - math, re, collections, argparse, sys, os – standard library

Optional external libraries:
    - Pillow                   – colour raster operations
    - svg.path or svgpathtools – alternative path parsing (auto-detected)
"""

from __future__ import annotations

import argparse
import collections
import copy
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# Optional imports
# ---------------------------------------------------------------------------

try:
    from PIL import Image, ImageDraw
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# Check for svg.path / svgpathtools
try:
    import svg.path as _svg_path_lib  # type: ignore
    HAS_SVG_PATH = True
except ImportError:
    _svg_path_lib = None
    HAS_SVG_PATH = False

try:
    import svgpathtools as _svg_path_tools_lib  # type: ignore
    HAS_SVG_PATH_TOOLS = True
except ImportError:
    _svg_path_tools_lib = None
    HAS_SVG_PATH_TOOLS = False

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

# A complex coordinate (x + y·j in Python)
C = complex

# A single stitch: (x_mm, y_mm, color_rgb_tuple)
Stitch = Tuple[float, float, Tuple[int, int, int]]

# PEC embroidery colour palette (36 common Brother-compatible colours,
# (r, g, b) as integers 0–255, index 0-based)
# Source: common Brother PES colour numbers 0–35.
PEC_PALETTE: List[Tuple[int, int, int]] = [
    (255, 255, 255),   # 0  white
    (0, 0, 0),         # 1  black
    (192, 0, 0),       # 2  red
    (255, 0, 0),       # 3  bright red
    (255, 128, 0),     # 4  orange
    (255, 165, 0),     # 5  dark orange
    (255, 255, 0),     # 6  yellow
    (128, 128, 0),     # 7  olive / dark yellow
    (128, 0, 128),     # 8  purple
    (255, 0, 255),     # 9  fuchsia / magenta
    (0, 0, 128),       # 10 dark blue
    (0, 0, 255),       # 11 blue
    (128, 0, 0),       # 12 maroon
    (0, 128, 128),     # 13 teal
    (0, 200, 0),       # 14 green
    (0, 255, 0),       # 15 bright green
    (192, 192, 192),   # 16 silver / light gray
    (128, 128, 128),   # 17 gray
    (255, 192, 203),   # 18 pink
    (255, 218, 185),   # 19 peach
    (100, 149, 237),   # 20 cornflower blue
    (65, 105, 225),    # 21 royal blue
    (220, 20, 60),     # 22 crimson
    (34, 139, 34),     # 23 forest green
    (255, 215, 0),     # 24 gold
    (255, 69, 0),      # 25 orange-red
    (250, 128, 114),   # 26 salmon
    (144, 238, 144),   # 27 light green
    (173, 216, 230),   # 28 light blue
    (255, 105, 180),   # 29 hot pink
    (70, 130, 180),    # 30 steel blue
    (0, 100, 0),       # 31 dark green
    (165, 42, 42),     # 32 brown
    (255, 160, 122),   # 33 light salmon
    (218, 165, 32),    # 34 goldenrod
    (119, 136, 153),   # 35 slate gray
]


# ---------------------------------------------------------------------------
# Named CSS colours (a subset of the full CSS palette)
# ---------------------------------------------------------------------------

NAMED_COLORS: Dict[str, Tuple[int, int, int]] = {
    "aliceblue": (240, 248, 255),
    "antiquewhite": (250, 235, 215),
    "aqua": (0, 255, 255),
    "aquamarine": (127, 255, 212),
    "azure": (240, 255, 255),
    "beige": (245, 245, 220),
    "bisque": (255, 228, 196),
    "black": (0, 0, 0),
    "blanchedalmond": (255, 235, 205),
    "blue": (0, 0, 255),
    "blueviolet": (138, 43, 226),
    "brown": (165, 42, 42),
    "burlywood": (222, 184, 135),
    "cadetblue": (95, 158, 160),
    "chartreuse": (127, 255, 0),
    "chocolate": (210, 105, 30),
    "coral": (255, 127, 80),
    "cornflowerblue": (100, 149, 237),
    "cornsilk": (255, 248, 220),
    "crimson": (220, 20, 60),
    "cyan": (0, 255, 255),
    "darkblue": (0, 0, 139),
    "darkcyan": (0, 139, 139),
    "darkgoldenrod": (184, 134, 11),
    "darkgray": (169, 169, 169),
    "darkgreen": (0, 100, 0),
    "darkgrey": (169, 169, 169),
    "darkkhaki": (189, 183, 107),
    "darkmagenta": (139, 0, 139),
    "darkolivegreen": (85, 107, 47),
    "darkorange": (255, 140, 0),
    "darkorchid": (153, 50, 204),
    "darkred": (139, 0, 0),
    "darksalmon": (233, 150, 122),
    "darkseagreen": (143, 188, 143),
    "darkslateblue": (72, 61, 139),
    "darkslategray": (47, 79, 79),
    "darkslategrey": (47, 79, 79),
    "darkturquoise": (0, 206, 209),
    "darkviolet": (148, 0, 211),
    "deeppink": (255, 20, 147),
    "deepskyblue": (0, 191, 255),
    "dimgray": (105, 105, 105),
    "dimgrey": (105, 105, 105),
    "dodgerblue": (30, 144, 255),
    "firebrick": (178, 34, 34),
    "floralwhite": (255, 250, 240),
    "forestgreen": (34, 139, 34),
    "fuchsia": (255, 0, 255),
    "gainsboro": (220, 220, 220),
    "ghostwhite": (248, 248, 255),
    "gold": (255, 215, 0),
    "goldenrod": (218, 165, 32),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "green": (0, 128, 0),
    "greenyellow": (173, 255, 47),
    "honeydew": (240, 255, 240),
    "hotpink": (255, 105, 180),
    "indianred": (205, 92, 92),
    "indigo": (75, 0, 130),
    "ivory": (255, 255, 240),
    "khaki": (240, 230, 140),
    "lavender": (230, 230, 250),
    "lavenderblush": (255, 240, 245),
    "lawngreen": (124, 252, 0),
    "lemonchiffon": (255, 250, 205),
    "lightblue": (173, 216, 230),
    "lightcoral": (240, 128, 128),
    "lightcyan": (224, 255, 255),
    "lightgoldenrodyellow": (250, 250, 210),
    "lightgray": (211, 211, 211),
    "lightgreen": (144, 238, 144),
    "lightgrey": (211, 211, 211),
    "lightpink": (255, 182, 193),
    "lightsalmon": (255, 160, 122),
    "lightseagreen": (32, 178, 170),
    "lightskyblue": (135, 206, 250),
    "lightslategray": (119, 136, 153),
    "lightslategrey": (119, 136, 153),
    "lightsteelblue": (176, 196, 222),
    "lightyellow": (255, 255, 224),
    "lime": (0, 255, 0),
    "limegreen": (50, 205, 50),
    "linen": (250, 240, 230),
    "magenta": (255, 0, 255),
    "maroon": (128, 0, 0),
    "mediumaquamarine": (102, 205, 170),
    "mediumblue": (0, 0, 205),
    "mediumorchid": (186, 85, 211),
    "mediumpurple": (147, 112, 219),
    "mediumseagreen": (60, 179, 113),
    "mediumslateblue": (123, 104, 238),
    "mediumspringgreen": (0, 250, 154),
    "mediumturquoise": (72, 209, 204),
    "mediumvioletred": (199, 21, 133),
    "midnightblue": (25, 25, 112),
    "mintcream": (245, 255, 250),
    "mistyrose": (255, 228, 225),
    "moccasin": (255, 228, 181),
    "navajowhite": (255, 222, 173),
    "navy": (0, 0, 128),
    "oldlace": (253, 245, 230),
    "olive": (128, 128, 0),
    "olivedrab": (107, 142, 35),
    "orange": (255, 165, 0),
    "orangered": (255, 69, 0),
    "orchid": (218, 112, 214),
    "palegoldenrod": (238, 232, 170),
    "palegreen": (152, 251, 152),
    "paleturquoise": (175, 238, 238),
    "palevioletred": (219, 112, 147),
    "papayawhip": (255, 239, 213),
    "peachpuff": (255, 218, 185),
    "peru": (205, 133, 63),
    "pink": (255, 192, 203),
    "plum": (221, 160, 221),
    "powderblue": (176, 224, 230),
    "purple": (128, 0, 128),
    "rebeccapurple": (102, 51, 153),
    "red": (255, 0, 0),
    "rosybrown": (188, 143, 143),
    "royalblue": (65, 105, 225),
    "saddlebrown": (139, 69, 19),
    "salmon": (250, 128, 114),
    "sandybrown": (244, 164, 96),
    "seagreen": (46, 139, 87),
    "seashell": (255, 245, 238),
    "sienna": (160, 82, 45),
    "silver": (192, 192, 192),
    "skyblue": (135, 206, 250),
    "slateblue": (106, 90, 205),
    "slategray": (112, 128, 144),
    "slategrey": (112, 128, 144),
    "snow": (255, 250, 250),
    "springgreen": (0, 255, 127),
    "steelblue": (70, 130, 180),
    "tan": (210, 180, 140),
    "teal": (0, 128, 128),
    "thistle": (216, 191, 216),
    "tomato": (255, 99, 71),
    "turquoise": (64, 224, 208),
    "violet": (238, 130, 238),
    "wheat": (245, 222, 179),
    "white": (255, 255, 255),
    "whitesmoke": (245, 245, 245),
    "yellow": (255, 255, 0),
    "yellowgreen": (154, 205, 50),
}


# ---------------------------------------------------------------------------
# Unit conversion
# ---------------------------------------------------------------------------

# Conversion from common CSS units to millimetres.
_UNIT_TO_MM: Dict[str, float] = {
    "px": 0.264583,   # 1 px ≈ 0.264583 mm  (96 dpi assumption)
    "pt": 0.352778,   # 1 pt = 1/72 inch
    "pc": 4.233333,   # 1 pc = 12 pt
    "in": 25.4,       # 1 inch = 25.4 mm
    "cm": 10.0,       # 1 cm = 10 mm
    "mm": 1.0,
    "em": 0.264583 * 16,  # assumed 1em = 16px
    "ex": 0.264583 * 8,   # assumed 1ex = 8px
}


def parse_css_length(value: str) -> float:
    """Parse a CSS length string (e.g. '12px', '2.5in', '50') into mm."""
    value = value.strip()
    # Try to match a number followed by optional units
    m = re.match(r'^([+-]?(?:\d+\.?\d*|\.\d+))\s*(px|pt|pc|in|cm|mm|em|ex)?$', value)
    if m:
        num = float(m.group(1))
        unit = m.group(2) or 'px'  # default to px
        if unit in _UNIT_TO_MM:
            return num * _UNIT_TO_MM[unit]
        return num  # bare number treated as px
    # Fallback
    return float(value) * _UNIT_TO_MM.get("px", 0.264583)


def parse_css_lengths(tokens: List[str]) -> List[float]:
    """Parse a whitespace-separated list of CSS length values."""
    return [parse_css_length(t) for t in tokens]


# ---------------------------------------------------------------------------
# Colour parsing
# ---------------------------------------------------------------------------

def parse_color(value: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """
    Parse a CSS colour value to (R, G, B) tuple.

    Supports:
        - Hex: #RGB, #RRGGBB, #RRGGBBAA, rgb(...), hsl(...)
        - Named colours
    Returns None for 'none' / 'auto' / empty.
    """
    if not value or value.strip().lower() in ('none', 'auto', 'inherit', ''):
        return None

    value = value.strip()
    lower = value.lower()

    # Named colour
    if lower in NAMED_COLORS:
        return NAMED_COLORS[lower]

    # Hex colours
    hex_match = re.match(r'^#([0-9a-f]{3,8})$', lower)
    if hex_match:
        h = hex_match.group(1)
        if len(h) == 3:
            r, g, b = int(h[0]*2, 16), int(h[1]*2, 16), int(h[2]*2, 16)
        elif len(h) == 4:
            r, g, b = int(h[0]*2, 16), int(h[1]*2, 16), int(h[2]*2, 16)
        elif len(h) == 6:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        elif len(h) == 8:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        else:
            return None
        return (r, g, b)

    # rgb() / rgba()
    rgb_match = re.match(
        r'rgba?\(\s*(\d+(?:\.\d+)?)\s*[,\s]\s*(\d+(?:\.\d+)?)\s*[,\s]\s*(\d+(?:\.\d+)?)\s*(?:[,/]\s*(\d+(?:\.\d+)?))?\s*\)',
        lower,
    )
    if rgb_match:
        r = int(float(rgb_match.group(1)))
        g = int(float(rgb_match.group(2)))
        b = int(float(rgb_match.group(3)))
        return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))

    # hsl()
    hsl_match = re.match(
        r'hsla?\(\s*(\d+(?:\.\d+)?)\s*[,\s]\s*(\d+(?:\.\d+)?)%\s*[,\s]\s*(\d+(?:\.\d+)?)%\s*(?:[,/]\s*(\d+(?:\.\d+)?))?\s*\)',
        lower,
    )
    if hsl_match:
        h_deg = float(hsl_match.group(1)) % 360
        s = float(hsl_match.group(2)) / 100.0
        l = float(hsl_match.group(3)) / 100.0
        return _hsl_to_rgb(h_deg, s, l)

    return None


def _hsl_to_rgb(h: float, s: float, l: float) -> Tuple[int, int, int]:
    """Convert HSL (h: 0-360, s: 0-1, l: 0-1) to RGB (0-255)."""
    if s == 0:
        v = int(round(l * 255))
        return (v, v, v)

    def hue2rgb(p: float, q: float, t: float) -> float:
        if t < 0:
            t += 1
        if t > 1:
            t -= 1
        if t < 1/6:
            return p + (q - p) * 6 * t
        if t < 1/2:
            return q
        if t < 2/3:
            return p + (q - p) * (2/3 - t) * 6
        return p

    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q
    r = hue2rgb(p, q, h / 360 + 1/3)
    g = hue2rgb(p, q, h / 360)
    b = hue2rgb(p, q, h / 360 - 1/3)
    return (int(round(max(0, min(255, r * 255)))),
            int(round(max(0, min(255, g * 255)))),
            int(round(max(0, min(255, b * 255)))))


# ---------------------------------------------------------------------------
# Color → PEC palette index
# ---------------------------------------------------------------------------

def nearest_pec_index(rgb: Tuple[int, int, int]) -> int:
    """Find the index of the closest colour in the PEC palette by Euclidean distance."""
    best_idx = 0
    best_dist = float('inf')
    for i, pec_rgb in enumerate(PEC_PALETTE):
        dr = rgb[0] - pec_rgb[0]
        dg = rgb[1] - pec_rgb[1]
        db = rgb[2] - pec_rgb[2]
        dist = dr * dr + dg * dg + db * db
        if dist < best_dist:
            best_dist = dist
            best_idx = i
    return best_idx


def rgb_to_pec_tuple(rgb: Tuple[int, int, int]) -> Tuple[int, int, int, int]:
    """Return (r, g, b, pec_index) for a given RGB colour."""
    idx = nearest_pec_index(rgb)
    return (*rgb, idx)


# ---------------------------------------------------------------------------
# SVG attribute helpers
# ---------------------------------------------------------------------------

def get_style_attr(elem: ET.Element) -> Dict[str, str]:
    """Parse the `style` attribute into a dict of CSS property → value."""
    style_str = elem.get('style', '')
    result: Dict[str, str] = {}
    for decl in style_str.split(';'):
        decl = decl.strip()
        if ':' in decl:
            prop, val = decl.split(':', 1)
            result[prop.strip().lower()] = val.strip()
    return result


def get_color_for_element(
    elem: ET.Element,
    default: Optional[Tuple[int, int, int]] = None,
    use_fill: bool = True,
) -> Optional[Tuple[int, int, int]]:
    """
    Determine the colour to use for drawing *elem*.

    Looks at fill, stroke, color, and inherited attributes.
    Returns an (R,G,B) tuple or None.
    """
    style = get_style_attr(elem)

    # 1. Try style attributes first
    if use_fill:
        fill = style.get('fill', elem.get('fill', ''))
    else:
        fill = ''
    stroke = style.get('stroke', elem.get('stroke', ''))

    # 2. Try fill
    if fill and fill.lower() not in ('none', 'auto'):
        c = parse_color(fill)
        if c:
            return c
        if fill.lower() == 'none':
            fill = None

    # 3. Try stroke
    if use_fill and stroke and stroke.lower() not in ('none', 'auto'):
        sw = style.get('stroke-width', elem.get('stroke-width', ''))
        sw_val = parse_css_length(sw) if sw else 0
        if sw_val > 0:
            c = parse_color(stroke)
            if c:
                return c

    # 4. Fallback to color attribute
    if use_fill:
        color_attr = style.get('color', elem.get('color', ''))
        if color_attr and color_attr.lower() not in ('none', 'auto'):
            c = parse_color(color_attr)
            if c:
                return c

    return default


def get_opacity(elem: ET.Element) -> float:
    """Get the opacity (0.0–1.0) of an SVG element."""
    style = get_style_attr(elem)
    for key in ('opacity', 'fill-opacity', 'stroke-opacity'):
        val = style.get(key, elem.get(key, '1'))
        try:
            return max(0.0, min(1.0, float(val)))
        except (ValueError, TypeError):
            continue
    return 1.0


# ---------------------------------------------------------------------------
# Bounding box
# ---------------------------------------------------------------------------

@dataclass
class BoundingBox:
    """Axis-aligned bounding box in mm."""
    min_x: float
    min_y: float
    max_x: float
    max_y: float

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def height(self) -> float:
        return self.max_y - self.min_y

    def center(self) -> Tuple[float, float]:
        return ((self.min_x + self.max_x) / 2,
                (self.min_y + self.max_y) / 2)


def compute_bbox(points: Sequence[C]) -> BoundingBox:
    """Compute bounding box from a sequence of complex coordinates."""
    if not points:
        return BoundingBox(0, 0, 0, 0)
    xs = [p.real for p in points]
    ys = [p.imag for p in points]
    return BoundingBox(min(xs), min(ys), max(xs), max(ys))


# ---------------------------------------------------------------------------
# SVG Path parser (pure Python, handles all standard SVG commands)
# ---------------------------------------------------------------------------

@dataclass
class PathCommand:
    """Represents one SVG path command with its arguments."""
    command: str       # 'M', 'L', 'C', 'Q', 'A', 'H', 'V', 'S', 'T', 'Z'
    abs: bool          # True = absolute coords, False = relative
    args: List[float]  # command-specific numeric arguments


def tokenize_path_data(d: str) -> List[Tuple[str, List[float]]]:
    """
    Tokenize an SVG *d* attribute string into (command, [args]) pairs.

    Handles: M, L, H, V, C, S, Q, T, A, Z (and lowercase relative forms).
    """
    # Normalize: replace common separators with spaces, then split
    d = d.strip()
    # Insert space before +/- if it follows a digit or 'e'/'E'
    d = re.sub(r'([+-])(?=[0-9])', r' \1', d)
    d = re.sub(r'(?<=[0-9eE])([+-])', r' \1', d)
    # Split on whitespace and commas
    tokens: List[str] = []
    current = ''
    for ch in d:
        if ch in (' ', '\t', '\n', '\r', ','):
            if current:
                tokens.append(current)
                current = ''
        else:
            current += ch
    if current:
        tokens.append(current)

    commands: List[Tuple[str, List[float]]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i].upper()
        if tok in ('M', 'L', 'H', 'V', 'C', 'S', 'Q', 'T', 'A', 'Z'):
            cmd = tokens[i].upper()
            abs_flag = cmd.isupper()
            args: List[float] = []
            # How many args this command expects for one instance
            if cmd == 'A':
                count = 7
            elif cmd in ('M', 'L', 'H', 'V', 'Z'):
                count = 1  # placeholder; we handle multi-pair specially
            else:
                count = 2  # L, H, V expect 1 pair = 2 args; C/S/Q/T expect 2 pairs = 4 args

            # Peek at what kind of argument follows
            rest = ' '.join(tokens[i + 1:]).upper().replace(',', ' ')
            if cmd == 'A':
                # Arc always has 7 args: rx ry x-axis-rotation large-arc-flag sweep-flag x y
                nargs = 7
            elif cmd in ('M', 'Z'):
                nargs = 0  # M handled specially, Z has no args
            elif cmd in ('H', 'V'):
                nargs = 1
            elif cmd == 'S':
                nargs = 4
            elif cmd == 'T':
                nargs = 2
            elif cmd == 'Q':
                nargs = 4
            else:
                nargs = 2  # L

            j = 0
            while j < nargs and (i + 1 + j) < len(tokens):
                try:
                    args.append(float(tokens[i + 1 + j]))
                except ValueError:
                    break
                j += 1

            commands.append((cmd, args))
            i += 1 + len(args)
        else:
            # Shouldn't happen with our tokenizer
            i += 1

    return commands


def parse_path(d: str) -> List[PathCommand]:
    """Parse an SVG path *d* attribute into a list of PathCommand objects."""
    tokens = tokenize_path_data(d)
    commands: List[PathCommand] = []
    for cmd, args in tokens:
        commands.append(PathCommand(command=cmd, abs=True, args=args))

    # If the first command is 'M', we need to track relative coords properly.
    # Re-parse using a more robust approach for relative commands.
    return _parse_path_robust(d)


# Matches a single path token: either a command letter, or a number.
# The number alternation handles signs, leading-dot decimals (".5"),
# scientific notation ("1e-3"), and compact runs like ".5.2" (matched as
# ".5" then ".2") that appear in optimised SVGs.
_PATH_TOKEN_RE = re.compile(
    r'([MmLlHhVvCcSsQqTtAaZz])'
    r'|([+-]?(?:\d*\.\d+|\d+)(?:[eE][+-]?\d+)?)'
)

# Numeric argument count per command (one repetition).
_CMD_ARGC = {'M': 2, 'L': 2, 'H': 1, 'V': 1, 'C': 6, 'S': 4, 'Q': 4, 'T': 2, 'A': 7}


def _parse_path_robust(d: str) -> List[PathCommand]:
    """Robust SVG path parser.

    Emits PathCommand objects whose ``command`` is always the *uppercase*
    letter and whose ``abs`` flag records whether the original was absolute
    (uppercase) or relative (lowercase).  ``execute_path`` relies on this:
    it branches on the uppercase command and uses ``abs`` to decide between
    absolute and relative interpretation.
    """
    d = d.strip()
    if not d:
        return []

    # Tokenize into ('cmd', letter) / ('num', float) pairs.
    tokens: List[Tuple[str, Any]] = []
    for m in _PATH_TOKEN_RE.finditer(d):
        if m.group(1) is not None:
            tokens.append(('cmd', m.group(1)))
        else:
            tokens.append(('num', float(m.group(2))))

    result: List[PathCommand] = []
    i = 0
    n = len(tokens)
    cur: Optional[str] = None  # current command letter (original case)

    while i < n:
        kind, val = tokens[i]
        if kind == 'cmd':
            cur = val
            i += 1
            if cur in ('Z', 'z'):
                result.append(PathCommand(command='Z', abs=cur.isupper(), args=[]))
                cur = None
            continue

        if cur is None:
            # A number with no preceding command — skip it.
            i += 1
            continue

        up = cur.upper()
        abs_flag = cur.isupper()
        argc = _CMD_ARGC.get(up)
        if argc is None:
            cur = None
            continue

        # Need `argc` numeric tokens for this element.
        if i + argc > n or any(tokens[i + k][0] != 'num' for k in range(argc)):
            # Not enough numeric args; bail out of this command.
            cur = None
            continue

        args = [tokens[i + k][1] for k in range(argc)]
        i += argc
        result.append(PathCommand(command=up, abs=abs_flag, args=args))

        # After an initial moveto, repeated coordinate pairs are implicit
        # linetos (absolute M -> L, relative m -> l).
        if up == 'M':
            cur = 'L' if abs_flag else 'l'

    return result


def _is_number(s: str) -> bool:
    """Check if a string looks like a number (possibly negative)."""
    try:
        float(s)
        return True
    except (ValueError, IndexError):
        return False


# ---------------------------------------------------------------------------
# Path execution – convert PathCommands to a sequence of points
# ---------------------------------------------------------------------------

def execute_path(
    commands: List[PathCommand],
    units_per_px: float = 1.0,
) -> List[C]:
    """
    Execute a list of PathCommand objects, returning a sequence of
    complex coordinates.
    """
    pts: List[C] = []
    pen: C = C(0, 0)  # current point
    start_point: Optional[C] = None  # for ClosePath
    prev_ctrl: Optional[C] = None    # for S/T smooth commands
    prev_q_ctrl: Optional[C] = None  # for T smooth quadratic

    for cmd in commands:
        if cmd.command == 'M':
            if cmd.abs:
                p = C(cmd.args[0], cmd.args[1])
            else:
                p = pen + C(cmd.args[0], cmd.args[1])
            pts.append(p)
            pen = p
            start_point = p
            prev_q_ctrl = None
        elif cmd.command == 'L':
            if cmd.abs:
                p = C(cmd.args[0], cmd.args[1])
            else:
                p = pen + C(cmd.args[0], cmd.args[1])
            pts.append(p)
            pen = p
            prev_q_ctrl = None
        elif cmd.command == 'H':
            x = cmd.args[0] if cmd.abs else pen.real + cmd.args[0]
            p = C(x, pen.imag)
            pts.append(p)
            pen = p
            prev_q_ctrl = None
        elif cmd.command == 'V':
            y = cmd.args[0] if cmd.abs else pen.imag + cmd.args[0]
            p = C(pen.real, y)
            pts.append(p)
            pen = p
            prev_q_ctrl = None
        elif cmd.command == 'C':
            if cmd.abs:
                c1 = C(cmd.args[0], cmd.args[1])
                c2 = C(cmd.args[2], cmd.args[3])
                end = C(cmd.args[4], cmd.args[5])
            else:
                c1 = pen + C(cmd.args[0], cmd.args[1])
                c2 = pen + C(cmd.args[2], cmd.args[3])
                end = pen + C(cmd.args[4], cmd.args[5])
            pts.append(end)
            prev_ctrl = c2
            prev_q_ctrl = None
            pen = end
        elif cmd.command == 'S':
            # Smooth cubic: first control point is reflection of previous
            if prev_ctrl is not None:
                cp1 = pen + (pen - prev_ctrl)
            else:
                cp1 = pen
            if cmd.abs:
                c2 = C(cmd.args[0], cmd.args[1])
                end = C(cmd.args[2], cmd.args[3])
            else:
                c2 = pen + C(cmd.args[0], cmd.args[1])
                end = pen + C(cmd.args[2], cmd.args[3])
            pts.append(end)
            prev_ctrl = c2
            prev_q_ctrl = None
            pen = end
        elif cmd.command == 'Q':
            if cmd.abs:
                cp = C(cmd.args[0], cmd.args[1])
                end = C(cmd.args[2], cmd.args[3])
            else:
                cp = pen + C(cmd.args[0], cmd.args[1])
                end = pen + C(cmd.args[2], cmd.args[3])
            pts.append(end)
            prev_q_ctrl = cp
            prev_ctrl = None
            pen = end
        elif cmd.command == 'T':
            # Smooth quadratic
            if prev_q_ctrl is not None:
                cp = pen + (pen - prev_q_ctrl)
            else:
                cp = pen
            if cmd.abs:
                end = C(cmd.args[0], cmd.args[1])
            else:
                end = pen + C(cmd.args[0], cmd.args[1])
            pts.append(end)
            prev_q_ctrl = cp
            prev_ctrl = None
            pen = end
        elif cmd.command == 'A':
            rx, ry = cmd.args[0], cmd.args[1]
            x_rot = cmd.args[2] * math.pi / 180
            large_arc = bool(cmd.args[3])
            sweep = bool(cmd.args[4])
            if cmd.abs:
                target = C(cmd.args[5], cmd.args[6])
            else:
                target = pen + C(cmd.args[5], cmd.args[6])

            arc_pts = _arc_to_cubic(pen, target, rx, ry, x_rot, large_arc, sweep)
            pts.extend(arc_pts[1:])  # skip first (pen)
            prev_ctrl = None
            prev_q_ctrl = None
            pen = target
        elif cmd.command == 'Z':
            if start_point is not None:
                pts.append(start_point)
                pen = start_point
            prev_ctrl = None
            prev_q_ctrl = None

    # Geometry above is computed in native user units; scale uniformly to mm.
    if units_per_px != 1.0:
        pts = [p * units_per_px for p in pts]

    return pts


def _arc_to_cubic(
    start: C,
    end: C,
    rx: float,
    ry: float,
    x_rot: float,
    large_arc: bool,
    sweep: bool,
) -> List[C]:
    """
    Convert an SVG elliptical arc to a sequence of cubic Bézier curves.
    Returns list of cubic control points (start, c1, c2, end).
    """
    rx = abs(rx)
    ry = abs(ry)

    # Convert start and end to the rotated coordinate system
    cos_r = math.cos(-x_rot)
    sin_r = math.sin(-x_rot)
    dx2 = (start.real - end.real) / 2
    dy2 = (start.imag - end.imag) / 2
    x1p = cos_r * dx2 + sin_r * dy2
    y1p = -sin_r * dx2 + cos_r * dy2

    # Clamp radii if needed
    lx_sq = x1p**2 + y1p**2
    if lx_sq > 0:
        scale = math.sqrt(lx_sq / (rx**2 + ry**2))
        if scale > 1:
            rx *= scale
            ry *= scale

    # Compute the centre of the arc
    rx_sq = rx**2
    ry_sq = ry**2
    x1p_sq = x1p**2
    y1p_sq = y1p**2

    coeff = (rx_sq * ry_sq - rx_sq * y1p_sq - ry_sq * x1p_sq)
    if coeff < 0:
        coeff = 0
    sign = -1 if (large_arc == sweep) else 1
    coef = sign * math.sqrt(coeff / (rx_sq * y1p_sq + ry_sq * x1p_sq))

    cxp = coef * (rx * y1p / ry)
    cyp = -coef * (ry * x1p / rx)

    # Transform centre back to original coordinates
    cos_x = math.cos(x_rot)
    sin_x = math.sin(x_rot)
    cx = cos_x * cxp - sin_x * cyp + (start.real + end.real) / 2
    cy = sin_x * cxp + cos_x * cyp + (start.imag + end.imag) / 2

    # Compute start and end angles
    ux = (x1p - cxp) / rx
    uy = (y1p - cyp) / ry
    vx = (-x1p - cxp) / rx
    vy = (-y1p - cyp) / ry

    # Calculate the total angle
    start_angle = math.atan2(uy, ux)
    end_angle = math.atan2(vy, vx)

    angle_diff = end_angle - start_angle
    # Normalize to desired sweep
    if sweep and angle_diff < 0:
        angle_diff += 2 * math.pi
    elif not sweep and angle_diff > 0:
        angle_diff -= 2 * math.pi

    # For large arc, clamp or extend
    if abs(angle_diff) > math.pi:
        if sweep:
            angle_diff = math.pi
        else:
            angle_diff = -math.pi

    # Convert arc to cubic beziers
    # Use at most 4 beziers per arc
    n_segments = max(1, min(4, int(math.ceil(abs(angle_diff) / (math.pi / 2)))))
    step = angle_diff / n_segments
    kappa = 4/3 * math.tan(step / 4)  # optimal kappa for cubic approximation

    result: List[C] = [start]
    for seg in range(n_segments):
        ang = start_angle + step * seg
        ang_next = ang + step

        # Start point
        sx = cx + rx * math.cos(ang)
        sy = cy + ry * math.sin(ang)
        result.append(C(sx, sy))

        # Control point 1
        c1x = cx + rx * (math.cos(ang) - kappa * math.sin(ang))
        c1y = cy + ry * (math.sin(ang) + kappa * math.cos(ang))
        result.append(C(c1x, c1y))

        # Control point 2
        c2x = cx + rx * (math.cos(ang_next) + kappa * math.sin(ang_next))
        c2y = cy + ry * (math.sin(ang_next) - kappa * math.cos(ang_next))
        result.append(C(c2x, c2y))

        # End point
        ex = cx + rx * math.cos(ang_next)
        ey = cy + ry * math.sin(ang_next)
        result.append(C(ex, ey))

    return result


# ---------------------------------------------------------------------------
# Stitch generation – subdivide paths into short segments
# ---------------------------------------------------------------------------

def _decasteljau(
    p0: C, p1: C, p2: C, p3: C,
    t: float,
) -> Tuple[C, C, C]:
    """
    Subdivide a cubic Bézier at parameter t using De Casteljau's algorithm.
    Returns ((p0_a, p1_a, p2_a, p3_a), (p0_b, p1_b, p2_b, p3_b)) – the two halves.
    """
    a = p0 + t * (p1 - p0)
    b = p1 + t * (p2 - p1)
    c = p2 + t * (p3 - p2)
    d = a + t * (b - a)
    e = b + t * (c - b)
    f = d + t * (e - d)
    return a, d, f, f, e, c, p3  # p0_a, p1_a, p2_a, p3_a=p0_b, p1_b, p2_b, p3_b


def _decasteljau_quad(
    p0: C, p1: C, p2: C,
    t: float,
) -> Tuple[C, C]:
    """Subdivide a quadratic Bézier at parameter t. Returns two halves."""
    a = p0 + t * (p1 - p0)
    b = p1 + t * (p2 - p1)
    c = a + t * (b - a)
    return a, c, c, b, p2  # p0_a, p1_a, p2_a, p0_b, p1_b, p2_b


def _cubic_bezier_length_estimate(
    p0: C, p1: C, p2: C, p3: C,
) -> float:
    """Estimate the length of a cubic Bézier curve."""
    # Simple polygonal approximation with 4 segments
    cp = p0
    total = 0.0
    for pt in (p1, p2, p3):
        total += abs(pt - cp)
        cp = pt
    return total


def _quad_bezier_length_estimate(
    p0: C, p1: C, p2: C,
) -> float:
    """Estimate the length of a quadratic Bézier curve."""
    return abs(p1 - p0) + abs(p2 - p1)


def _subdivide_cubic_to_stitches(
    p0: C, p1: C, p2: C, p3: C,
    max_len: float,
) -> List[C]:
    """
    Subdivide a cubic Bézier into segments no longer than *max_len*.
    Uses recursive subdivision until each segment is short enough.
    """
    # Check if we can approximate directly with one segment
    if _cubic_bezier_length_estimate(p0, p1, p2, p3) < max_len:
        return [p0, p3]

    # Check if the chord is short enough – quick reject
    chord = abs(p3 - p0)
    if chord < max_len:
        # Use quadratic approximation: midpoint of the curve
        # De Casteljau at t=0.5 to find the midpoint
        m0 = (p0 + p1) / 2
        m1 = (p1 + p2) / 2
        m2 = (p2 + p3) / 2
        mid = (m0 + 2*m1 + m2) / 4
        if abs(p3 - mid) < max_len * 0.5:
            return [p0, p3]

    # Recursive subdivision
    a, d, f = (p0 + p1) / 2, (p1 + p2) / 2, (p2 + p3) / 2
    left = (p0 + a) / 2
    right = (f + p3) / 2
    mid2 = (a + 2*d + f) / 4
    right2 = (d + 2*f + right) / 4

    return (_subdivide_cubic_to_stitches(p0, left, mid2, right2, max_len)
            + _subdivide_cubic_to_stitches(right2, right2, right, p3, max_len)[1:])


def _subdivide_quad_to_stitches(
    p0: C, p1: C, p2: C,
    max_len: float,
) -> List[C]:
    """Subdivide a quadratic Bézier into short segments."""
    if _quad_bezier_length_estimate(p0, p1, p2) < max_len:
        return [p0, p2]

    mid = (p0 + 2*p1 + p2) / 4
    if abs(p2 - mid) < max_len * 0.5:
        return [p0, p2]

    a = (p0 + p1) / 2
    b = (p1 + p2) / 2
    return (_subdivide_quad_to_stitches(p0, a, mid, max_len)
            + _subdivide_quad_to_stitches(mid, b, p2, max_len)[1:])


def _arc_to_stitches(
    start: C, end: C,
    rx: float, ry: float,
    x_rot: float,
    large_arc: bool,
    sweep: bool,
    max_len: float,
) -> List[C]:
    """Convert an SVG arc to stitches (points)."""
    # First convert to beziers
    beziers = _arc_to_cubic(start, end, rx, ry, x_rot, large_arc, sweep)
    # beziers is [start, c1, c2, end, ...] triplets
    # Actually returns [p0, c1, c2, p1, c1', c2', p2, ...]
    # Each group of 4 is a cubic bezier: [start, cp1, cp2, end]

    pts: List[C] = []
    i = 0
    while i + 3 < len(beziers):
        segment = beziers[i:i+4]
        seg_pts = _subdivide_cubic_to_stitches(
            segment[0], segment[1], segment[2], segment[3], max_len)
        pts.extend(seg_pts[1:])  # skip first point (it's the previous end)
        i += 4

    return pts


def path_to_stitches(
    commands: List[PathCommand],
    units_per_px: float = 1.0,
    stitch_length_mm: float = 2.0,
) -> List[C]:
    """
    Convert SVG path commands to a list of stitch coordinates (complex).

    Returns points in mm (already converted).
    """
    # Execute path to get the raw geometry
    raw_pts = execute_path(commands, units_per_px)

    if len(raw_pts) < 2:
        return raw_pts

    # Convert mm to actual coordinates
    # The execute_path already scaled by units_per_px.
    # If units_per_px represents mm per pixel, then raw_pts are in mm.

    stitches: List[C] = []
    i = 0

    while i < len(raw_pts) - 1:
        p0 = raw_pts[i]
        p1 = raw_pts[i + 1]
        dist = abs(p1 - p0)

        if dist < 1e-8:
            i += 1
            continue

        # If this is a very long segment, subdivide
        if dist > stitch_length_mm:
            n = max(1, int(math.ceil(dist / stitch_length_mm)))
            for j in range(n):
                t = j / n
                t_next = (j + 1) / n
                stitches.append(p0 + t * (p1 - p0))
            stitches.append(p1)
        else:
            stitches.append(p1)

        i += 1

    return stitches


def path_to_stitches_from_elements(
    commands: List[PathCommand],
    units_per_px: float,
    stitch_length_mm: float,
    element: ET.Element,
) -> Tuple[List[C], Optional[Tuple[int, int, int]]]:
    """
    Convert path commands to stitches, also extracting the element's colour.
    Returns (list_of_points_in_mm, colour_or_None).
    """
    colour = get_color_for_element(element, default=(0, 0, 0))
    pts = path_to_stitches(commands, units_per_px, stitch_length_mm)
    return pts, colour


# ---------------------------------------------------------------------------
# SVG parsing – extract paths with their rendering attributes
# ---------------------------------------------------------------------------

# A 2x3 affine transform, stored as (a, b, c, d, e, f), mapping
#   x' = a*x + c*y + e
#   y' = b*x + d*y + f
Matrix = Tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass
class RenderedPath:
    """A single path from SVG with its rendering data."""
    commands: List[PathCommand]
    colour: Optional[Tuple[int, int, int]]
    fill_opacity: float
    stroke_opacity: float
    path_element: ET.Element  # the original <path> or other element
    transform: Matrix = IDENTITY  # accumulated transform from ancestors


def _mat_mul(m1: Matrix, m2: Matrix) -> Matrix:
    """Compose two affine matrices so the result applies *m2* then *m1*."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_matrix(points: List[C], m: Matrix) -> List[C]:
    """Apply an affine matrix to a list of complex points."""
    if m == IDENTITY:
        return points
    a, b, c, d, e, f = m
    return [C(a * p.real + c * p.imag + e, b * p.real + d * p.imag + f)
            for p in points]


def parse_transform(transform_str: str) -> Matrix:
    """Parse an SVG ``transform`` attribute into a single affine matrix.

    Supports ``matrix``, ``translate``, ``scale``, ``rotate`` (with optional
    centre), ``skewX`` and ``skewY``, applied left-to-right as in SVG.
    Unknown functions are ignored.
    """
    if not transform_str:
        return IDENTITY

    result = IDENTITY
    for name, raw_args in re.findall(r'(\w+)\s*\(([^)]*)\)', transform_str):
        nums = [float(x) for x in re.findall(
            r'[+-]?(?:\d*\.\d+|\d+)(?:[eE][+-]?\d+)?', raw_args)]
        m = IDENTITY
        if name == 'matrix' and len(nums) == 6:
            m = (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])
        elif name == 'translate' and nums:
            tx = nums[0]
            ty = nums[1] if len(nums) > 1 else 0.0
            m = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif name == 'scale' and nums:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            m = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == 'rotate' and nums:
            ang = math.radians(nums[0])
            cos_a, sin_a = math.cos(ang), math.sin(ang)
            rot = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                rot = _mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), rot)
                rot = _mat_mul(rot, (1.0, 0.0, 0.0, 1.0, -cx, -cy))
            m = rot
        elif name == 'skewX' and nums:
            m = (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0, 0.0, 0.0)
        elif name == 'skewY' and nums:
            m = (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0, 0.0, 0.0)
        result = _mat_mul(result, m)
    return result


def parse_svg(svg_content: str) -> List[RenderedPath]:
    """
    Parse SVG content (string or file path) and return a list of
    RenderedPath objects with their geometry and colour data.
    """
    # Check if it's a file path or raw content
    if os.path.isfile(svg_content):
        tree = ET.parse(svg_content)
        root = tree.getroot()
    else:
        root = ET.fromstring(svg_content)

    # Find the SVG namespace
    ns = ''
    ns_match = re.match(r'\{(.+?)\}', root.tag)
    if ns_match:
        ns = ns_match.group(1)

    def qname(tag: str) -> str:
        return f'{{{ns}}}{tag}' if ns else tag

    # Determine viewBox and dimensions for unit conversion
    svg_width = root.get('width', '100%')
    svg_height = root.get('height', '100%')
    viewBox = root.get('viewBox', '')

    # Parse viewBox
    if viewBox:
        parts = viewBox.split()
        vb_x, vb_y, vb_w, vb_h = float(parts[0]), float(parts[1]), float(parts[2]), float(parts[3])
    else:
        vb_x, vb_y = 0.0, 0.0
        # Try to get width/height from the SVG element
        if svg_width.endswith('px'):
            vb_w = float(svg_width[:-2])
        elif svg_width in _UNIT_TO_MM:
            vb_w = parse_css_length(svg_width)
        else:
            try:
                vb_w = float(svg_width)
            except ValueError:
                vb_w = 800  # common default

        if svg_height.endswith('px'):
            vb_h = float(svg_height[:-2])
        elif svg_height in _UNIT_TO_MM:
            vb_h = parse_css_length(svg_height)
        else:
            try:
                vb_h = float(svg_height)
            except ValueError:
                vb_h = 600

    # Calculate units_per_px (mm per SVG coordinate unit)
    if vb_w > 0 and vb_h > 0:
        svg_w_mm = parse_css_length(svg_width) if svg_width and svg_width != '100%' else vb_w
        svg_h_mm = parse_css_length(svg_height) if svg_height and svg_height != '100%' else vb_h
        if svg_w_mm == 0:
            svg_w_mm = vb_w
        if svg_h_mm == 0:
            svg_h_mm = vb_h
        # We'll compute scale factor later based on target dimensions
        units_per_px_w = svg_w_mm / vb_w if vb_w > 0 else 1.0
        units_per_px_h = svg_h_mm / vb_h if vb_h > 0 else 1.0
        units_per_px = min(units_per_px_w, units_per_px_h) if vb_w > 0 and vb_h > 0 else 1.0
    else:
        units_per_px = 1.0

    rendered_paths: List[RenderedPath] = []
    drawable = ('path', 'line', 'rect', 'circle', 'ellipse', 'polygon', 'polyline')
    # Subtrees that define reusable/clipping content but are not drawn directly.
    skip = ('defs', 'symbol', 'clippath', 'mask', 'pattern', 'marker')

    def walk(elem: ET.Element, parent_matrix: Matrix) -> None:
        tag = (elem.tag.split('}')[-1] if '}' in elem.tag else elem.tag).lower()
        if tag in skip:
            return
        matrix = _mat_mul(parent_matrix, parse_transform(elem.get('transform', '')))

        if tag in drawable:
            commands = _element_to_commands(elem, tag)
            if commands:
                rendered_paths.append(RenderedPath(
                    commands=commands,
                    colour=get_color_for_element(elem),
                    fill_opacity=get_opacity(elem),
                    stroke_opacity=get_opacity(elem),
                    path_element=elem,
                    transform=matrix,
                ))

        for child in elem:
            walk(child, matrix)

    walk(root, IDENTITY)

    return rendered_paths, units_per_px, (vb_w, vb_h)


def _element_to_commands(elem: ET.Element, tag: str) -> List[PathCommand]:
    """Convert an SVG element to a list of PathCommands."""
    if tag == 'path':
        d = elem.get('d', '')
        if not d:
            return []
        return parse_path(d)

    # Other elements – convert to path commands manually
    if tag == 'line':
        x1 = float(elem.get('x1', 0))
        y1 = float(elem.get('y1', 0))
        x2 = float(elem.get('x2', 0))
        y2 = float(elem.get('y2', 0))
        return [
            PathCommand('M', True, [x1, y1]),
            PathCommand('L', True, [x2, y2]),
        ]

    if tag == 'rect':
        x = float(elem.get('x', 0))
        y = float(elem.get('y', 0))
        w = float(elem.get('width', 0))
        h = float(elem.get('height', 0))
        if w <= 0 or h <= 0:
            return []
        return [
            PathCommand('M', True, [x, y]),
            PathCommand('L', True, [x + w, y]),
            PathCommand('L', True, [x + w, y + h]),
            PathCommand('L', True, [x, y + h]),
            PathCommand('Z', True, []),
        ]

    if tag == 'circle':
        cx = float(elem.get('cx', 0))
        cy = float(elem.get('cy', 0))
        r = float(elem.get('r', 0))
        if r <= 0:
            return []
        # Approximate circle with 4 cubic beziers
        kappa = 4 / 3 * (math.sqrt(2) - 1)
        pts = [
            C(cx + r, cy),
            C(cx + r, cy - r * kappa),
            C(cx + r * kappa, cy - r),
            C(cx, cy - r),
            C(cx - r * kappa, cy - r),
            C(cx - r, cy - r * kappa),
            C(cx - r, cy),
            C(cx - r, cy + r * kappa),
            C(cx - r * kappa, cy + r),
            C(cx, cy + r),
            C(cx + r * kappa, cy + r),
            C(cx + r, cy + r * kappa),
            C(cx + r, cy),
        ]
        cmds: List[PathCommand] = [PathCommand('M', True, [pts[0].real, pts[0].imag])]
        for i in range(1, len(pts), 3):
            cmds.append(PathCommand('C', True, [
                pts[i].real, pts[i].imag,
                pts[i+1].real, pts[i+1].imag,
                pts[i+2].real, pts[i+2].imag,
            ]))
        return cmds

    if tag == 'ellipse':
        cx = float(elem.get('cx', 0))
        cy = float(elem.get('cy', 0))
        rx = float(elem.get('rx', 0))
        ry = float(elem.get('ry', 0))
        if rx <= 0 or ry <= 0:
            return []
        kappa = 4 / 3 * (math.sqrt(2) - 1)
        pts = [
            C(cx + rx, cy),
            C(cx + rx, cy - ry * kappa),
            C(cx + rx * kappa, cy - ry),
            C(cx, cy - ry),
            C(cx - rx * kappa, cy - ry),
            C(cx - rx, cy - ry * kappa),
            C(cx - rx, cy),
            C(cx - rx, cy + ry * kappa),
            C(cx - rx * kappa, cy + ry),
            C(cx, cy + ry),
            C(cx + rx * kappa, cy + ry),
            C(cx + rx, cy + ry * kappa),
            C(cx + rx, cy),
        ]
        cmds: List[PathCommand] = [PathCommand('M', True, [pts[0].real, pts[0].imag])]
        for i in range(1, len(pts), 3):
            cmds.append(PathCommand('C', True, [
                pts[i].real, pts[i].imag,
                pts[i+1].real, pts[i+1].imag,
                pts[i+2].real, pts[i+2].imag,
            ]))
        return cmds

    if tag in ('polygon', 'polyline'):
        points_str = elem.get('points', '')
        # Replace commas with spaces so float() works on all tokens
        points_str = points_str.replace(',', ' ')
        coords = []
        for token in points_str.split():
            try:
                coords.append(float(token))
            except ValueError:
                continue
        if len(coords) < 4:
            return []
        cmds: List[PathCommand] = [
            PathCommand('M', True, [coords[0], coords[1]])
        ]
        for i in range(2, len(coords), 2):
            cmds.append(PathCommand('L', True, [coords[i], coords[i+1]]))
        if tag == 'polygon':
            cmds.append(PathCommand('Z', True, []))
        return cmds

    return []


# ---------------------------------------------------------------------------
# SVGConverter class
# ---------------------------------------------------------------------------

class SVGConverter:
    """
    Convert SVG files to embroidery stitch data.

    Usage:
        converter = SVGConverter('input.svg')
        stitches = converter.convert(
            target_width_mm=100,
            target_height_mm=100,
            stitch_length_mm=2.0,
        )
    """

    def __init__(self, svg_file_or_string: str):
        """
        Initialize with an SVG file path or SVG content string.

        Args:
            svg_file_or_string: Path to an SVG file, or raw SVG content.
        """
        self._svg_content = svg_file_or_string
        self._parsed: Optional[Tuple[List[RenderedPath], float, Tuple[float, float]]] = None
        self._dimensions: Optional[BoundingBox] = None
        self._parse()

    def _parse(self):
        """Parse the SVG content and cache results."""
        if self._parsed is not None:
            return

        try:
            result = parse_svg(self._svg_content)
            if isinstance(result, tuple) and len(result) == 3:
                self._rendered_paths, self._units_per_px, self._view_box = result
            else:
                self._rendered_paths = result
                self._units_per_px = 1.0
                self._view_box = (1.0, 1.0)
        except ET.ParseError:
            # If XML parsing fails, treat the whole thing as raw path data
            self._rendered_paths = []
            self._units_per_px = 1.0
            self._view_box = (1.0, 1.0)

        self._compute_dimensions()

    def _path_points(self, rp: RenderedPath) -> List[C]:
        """Execute one path's geometry to mm points, applying its transform.

        Geometry is evaluated in native user units, the element's accumulated
        transform (from ancestor ``<g>`` elements etc.) is applied in that
        same space, then the whole thing is scaled to mm by ``units_per_px``.
        """
        pts = execute_path(rp.commands, 1.0)
        pts = _apply_matrix(pts, rp.transform)
        if self._units_per_px != 1.0:
            pts = [p * self._units_per_px for p in pts]
        return pts

    def _compute_dimensions(self):
        """Compute the bounding box of the SVG in its native units."""
        all_points: List[C] = []
        for rp in self._rendered_paths:
            all_points.extend(self._path_points(rp))

        self._dimensions = compute_bbox(all_points)
        # Ensure non-zero dimensions
        if self._dimensions.width == 0 and self._dimensions.height == 0:
            self._dimensions = BoundingBox(0, 0, 100, 100)

    def iter_polylines(self) -> List[Tuple[List[Tuple[float, float]], Tuple[int, int, int]]]:
        """Return the design as flattened polylines for previewing.

        Each entry is ``(points, (r, g, b))`` where *points* is a list of
        ``(x_mm, y_mm)`` for one continuous subpath (split at moveto jumps).
        This is the same geometry the converter turns into stitches, so the
        preview matches what will actually be embroidered.
        """
        self._parse()
        out: List[Tuple[List[Tuple[float, float]], Tuple[int, int, int]]] = []

        def emit(commands: List[PathCommand], rp: RenderedPath) -> None:
            pts = execute_path(commands, 1.0)
            pts = _apply_matrix(pts, rp.transform)
            if self._units_per_px != 1.0:
                pts = [p * self._units_per_px for p in pts]
            if len(pts) >= 2:
                colour = rp.colour if rp.colour is not None else (60, 60, 60)
                out.append(([(p.real, p.imag) for p in pts], colour))

        for rp in self._rendered_paths:
            # Split commands into subpaths at each moveto so pen jumps are
            # not drawn as connecting lines.
            sub: List[PathCommand] = []
            for cmd in rp.commands:
                if cmd.command == 'M' and sub:
                    emit(sub, rp)
                    sub = [cmd]
                else:
                    sub.append(cmd)
            if sub:
                emit(sub, rp)
        return out

    def get_dimensions(self) -> BoundingBox:
        """
        Return the bounding box dimensions of the SVG in its native units (mm).

        Returns:
            BoundingBox with min_x, min_y, max_x, max_x in mm.
        """
        return self._dimensions

    def convert(
        self,
        target_width_mm: Optional[float] = None,
        target_height_mm: Optional[float] = None,
        stitch_length_mm: float = 2.0,
        flip_y: bool = False,
        offset_x: float = 0.0,
        offset_y: float = 0.0,
    ) -> List[Tuple[float, float, Tuple[int, int, int], int]]:
        """
        Convert SVG to embroidery stitches.

        Args:
            target_width_mm:  Target width in mm. If None, uses SVG's natural width.
            target_height_mm: Target height in mm. If None, uses SVG's natural height.
            stitch_length_mm: Maximum stitch length in mm (default 2.0).
            flip_y:           Flip the Y-axis (embroidery convention).
            offset_x:         X offset in mm from the hoop origin.
            offset_y:         Y offset in mm from the hoop origin.

        Returns:
            A list of tuples: (x_mm, y_mm, (r, g, b), pec_palette_index),
            grouped by thread changes (stitches with the same colour are adjacent).
        """
        self._parse()

        bbox = self._dimensions
        native_w = bbox.width
        native_h = bbox.height

        # Determine scaling
        if target_width_mm is None:
            target_width_mm = native_w
        if target_height_mm is None:
            target_height_mm = native_h

        # Scale factors (use the smaller one to maintain aspect ratio, or match both)
        scale_x = target_width_mm / native_w if native_w > 0 else 1.0
        scale_y = target_height_mm / native_h if native_h > 0 else 1.0
        # Use the minimum scale to fit within the target, or the specified one
        scale = min(scale_x, scale_y) if target_width_mm and target_height_mm else max(scale_x, scale_y)

        # If user specified both dimensions independently, use the average
        # to preserve aspect ratio when they don't match
        if target_width_mm and target_height_mm:
            if native_w > 0 and native_h > 0:
                ratio_svg = native_w / native_h
                ratio_target = target_width_mm / target_height_mm
                if ratio_svg != ratio_target:
                    # Fit to the tighter dimension
                    scale = min(target_width_mm / native_w, target_height_mm / native_h)

        # Compute offset to center the design
        if native_w > 0:
            scaled_w = native_w * scale
            center_x = offset_x + (target_width_mm - scaled_w) / 2
        else:
            center_x = offset_x

        if native_h > 0:
            scaled_h = native_h * scale
            center_y = offset_y + (target_height_mm - scaled_h) / 2
        else:
            center_y = offset_y

        # Process each rendered path
        all_stitches: List[Tuple[float, float, Tuple[int, int, int], int]] = []

        for rp in self._rendered_paths:
            colour = rp.colour
            if colour is None:
                colour = (0, 0, 0)  # default black

            # Get path points in mm with the element's transform applied
            raw_pts = self._path_points(rp)

            # Convert to stitches
            raw_stitches: List[C] = []
            for j in range(len(raw_pts) - 1):
                p0 = raw_pts[j]
                p1 = raw_pts[j + 1]
                dist = abs(p1 - p0)

                if dist < 1e-8:
                    continue

                if dist > stitch_length_mm / scale:
                    n = max(1, int(math.ceil(dist / (stitch_length_mm / scale))))
                    for k in range(n):
                        t = k / n
                        pt = p0 + t * (p1 - p0)
                        raw_stitches.append(pt)
                    raw_stitches.append(p1)
                else:
                    raw_stitches.append(p1)

            # Apply transformations: scale, shift to center, flip, offset
            for pt in raw_stitches:
                # Scale
                x = pt.real * scale
                y = pt.imag * scale

                # Shift so design is centred
                x += center_x
                y += center_y

                # Flip Y if requested
                if flip_y:
                    y = target_height_mm - y if target_height_mm else -y

                # Apply offset
                x += offset_x
                y += offset_y

                pec_idx = nearest_pec_index(colour)
                all_stitches.append((x, y, colour, pec_idx))

            # Handle trim/jump: Add a special "trim" marker between colour changes
            # This is typically represented as a colour change in the stitch list

        return all_stitches

    def get_colored_stitch_groups(self) -> List[List[Tuple[float, float, Tuple[int, int, int], int]]]:
        """
        Get stitches grouped by colour (thread changes).

        Returns:
            List of stitch groups, each group containing stitches of the same colour.
        """
        self._parse()
        all_stitches = self.convert()

        groups: List[List[Tuple[float, float, Tuple[int, int, int], int]]] = []
        current_group: List[Tuple[float, float, Tuple[int, int, int], int]] = []

        for stitch in all_stitches:
            if current_group and current_group[-1][3] != stitch[3]:
                # Colour changed
                if current_group:
                    groups.append(current_group)
                current_group = [stitch]
            else:
                current_group.append(stitch)

        if current_group:
            groups.append(current_group)

        return groups


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    """Command-line interface for svg_converter."""
    parser = argparse.ArgumentParser(
        description='Convert SVG files to embroidery stitch data.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python svg_converter.py input.svg output.pes
  python svg_converter.py input.svg --width 100 --height 100 --stitch-length 2.0
  python svg_converter.py input.svg --format json
        """,
    )

    parser.add_argument('input', help='Input SVG file path')
    parser.add_argument('output', nargs='?', help='Output file path (default: stdout)')
    parser.add_argument('--width', '-w', type=float, default=None,
                        help='Target width in mm')
    parser.add_argument('--height', '-H', type=float, default=None,
                        help='Target height in mm')
    parser.add_argument('--stitch-length', '-s', type=float, default=2.0,
                        help='Maximum stitch length in mm (default: 2.0)')
    parser.add_argument('--flip-y', action='store_true', default=False,
                        help='Flip the Y axis')
    parser.add_argument('--offset-x', type=float, default=0.0,
                        help='X offset in mm')
    parser.add_argument('--offset-y', type=float, default=0.0,
                        help='Y offset in mm')
    parser.add_argument('--format', '-f', choices=['json', 'csv', 'stam'],
                        default='json', help='Output format (default: json)')

    args = parser.parse_args()

    # Parse SVG
    try:
        converter = SVGConverter(args.input)
    except Exception as e:
        print(f"Error: Failed to parse SVG: {e}", file=sys.stderr)
        sys.exit(1)

    # Convert
    stitches = converter.convert(
        target_width_mm=args.width,
        target_height_mm=args.height,
        stitch_length_mm=args.stitch_length,
        flip_y=args.flip_y,
        offset_x=args.offset_x,
        offset_y=args.offset_y,
    )

    dimensions = converter.get_dimensions()
    groups = converter.get_colored_stitch_groups()

    # Output
    if args.format == 'json':
        import json
        output = {
            'dimensions': {
                'width_mm': dimensions.width,
                'height_mm': dimensions.height,
                'min_x': dimensions.min_x,
                'min_y': dimensions.min_y,
            },
            'stitch_count': len(stitches),
            'color_groups': len(groups),
            'stitches': stitches,
        }
        result = json.dumps(output, indent=2)
    elif args.format == 'csv':
        result = 'x_mm,y_mm,r,g,b,pec_index\n'
        for sx, sy, rgb, idx in stitches:
            result += f"{sx:.3f},{sy:.3f},{rgb[0]},{rgb[1]},{rgb[2]},{idx}\n"
    elif args.format == 'stam':
        # Simple custom format
        result = f"; STAM format – {len(stitches)} stitches, {len(groups)} colours\n"
        result += f"; Dimensions: {dimensions.width:.1f} x {dimensions.height:.1f} mm\n"
        for group in groups:
            if group:
                r, g, b, idx = group[0][2][0], group[0][2][1], group[0][2][2], group[0][3]
                result += f"THREAD {idx} ({r},{g},{b})\n"
                for sx, sy, _, _ in group:
                    result += f"    {sx:.2f},{sy:.2f}\n"

    if args.output:
        with open(args.output, 'w') as f:
            f.write(result)
        print(f"Written {len(stitches)} stitches to {args.output}", file=sys.stderr)
    else:
        print(result)

    # Print summary
    print(f"Stitches: {len(stitches)}", file=sys.stderr)
    print(f"Colour groups: {len(groups)}", file=sys.stderr)
    print(f"Dimensions: {dimensions.width:.1f} x {dimensions.height:.1f} mm", file=sys.stderr)


if __name__ == '__main__':
    main()
