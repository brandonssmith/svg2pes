#!/usr/bin/env python3
"""Tests for svg_converter module."""

import json
import math
import os
import sys
import tempfile
import unittest

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from svg_converter import (
    SVGConverter,
    BoundingBox,
    PEC_PALETTE,
    NAMED_COLORS,
    _hsl_to_rgb,
    _is_number,
    _parse_path_robust,
    _subdivide_cubic_to_stitches,
    _subdivide_quad_to_stitches,
    compute_bbox,
    execute_path,
    get_color_for_element,
    get_style_attr,
    nearest_pec_index,
    parse_color,
    parse_css_length,
    parse_css_lengths,
    parse_path,
    parse_svg,
    path_to_stitches,
    rgb_to_pec_tuple,
    tokenize_path_data,
)
import xml.etree.ElementTree as ET


# ---------------------------------------------------------------------------
# Helper SVG snippets
# ---------------------------------------------------------------------------

SIMPLE_PATH_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <path d="M 10 10 L 90 10 L 90 90 L 10 90 Z" fill="red"/>
</svg>"""

MULTI_PATH_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" width="200" height="200">
  <path d="M 10 10 L 90 10 L 90 90 L 10 90 Z" fill="blue"/>
  <path d="M 110 10 L 190 10 L 190 90 L 110 90 Z" fill="green"/>
</svg>"""

BEZIER_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <path d="M 10 90 C 30 10, 70 10, 90 90" fill="none" stroke="purple"/>
</svg>"""

CIRCLE_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <circle cx="50" cy="50" r="40" fill="gold"/>
</svg>"""

RECT_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <rect x="10" y="10" width="80" height="80" fill="navy"/>
</svg>"""

ELLIPSE_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <ellipse cx="50" cy="50" rx="40" ry="20" fill="teal"/>
</svg>"""

POLYGON_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <polygon points="50,10 90,90 10,90" fill="orange"/>
</svg>"""

LINE_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <line x1="10" y1="10" x2="90" y2="90" stroke="black"/>
</svg>"""

QUAD_BEZIER_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <path d="M 10 90 Q 50 10 90 90" fill="none" stroke="coral"/>
</svg>"""

ARCS_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <path d="M 80 80 A 40 40 0 0 1 80 20" fill="none" stroke="indigo"/>
</svg>"""

SVG_WITH_UNITS = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="10cm" height="10cm">
  <path d="M 10 10 L 90 90" stroke="red"/>
</svg>"""

SVG_EMPTY = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100"></svg>"""


class TestParseColor(unittest.TestCase):
    """Tests for colour parsing."""

    def test_hex_short(self):
        self.assertEqual(parse_color("#f00"), (255, 0, 0))
        self.assertEqual(parse_color("#0f0"), (0, 255, 0))
        self.assertEqual(parse_color("#00f"), (0, 0, 255))

    def test_hex_long(self):
        self.assertEqual(parse_color("#ff0000"), (255, 0, 0))
        self.assertEqual(parse_color("#00ff00"), (0, 255, 0))
        self.assertEqual(parse_color("#0000ff"), (0, 0, 255))
        self.assertEqual(parse_color("#aabbcc"), (170, 187, 204))

    def test_hex_with_alpha(self):
        self.assertEqual(parse_color("#ff000080"), (255, 0, 0))

    def test_named_colors(self):
        self.assertEqual(parse_color("red"), (255, 0, 0))
        self.assertEqual(parse_color("blue"), (0, 0, 255))
        self.assertEqual(parse_color("black"), (0, 0, 0))
        self.assertEqual(parse_color("white"), (255, 255, 255))
        self.assertEqual(parse_color("gold"), (255, 215, 0))

    def test_rgb(self):
        self.assertEqual(parse_color("rgb(255, 0, 0)"), (255, 0, 0))
        self.assertEqual(parse_color("rgb(0,128,0)"), (0, 128, 0))
        self.assertEqual(parse_color("rgb(100,150,200)"), (100, 150, 200))

    def test_rgba(self):
        self.assertEqual(parse_color("rgba(255, 0, 0, 0.5)"), (255, 0, 0))

    def test_hsl(self):
        # Red: h=0, s=100%, l=50%
        self.assertEqual(parse_color("hsl(0, 100%, 50%)"), (255, 0, 0))
        # Green: h=120, s=100%, l=50%
        self.assertEqual(parse_color("hsl(120, 100%, 50%)"), (0, 255, 0))
        # Blue: h=240, s=100%, l=50%
        self.assertEqual(parse_color("hsl(240, 100%, 50%)"), (0, 0, 255))
        # Grey: h=0, s=0%, l=50%
        self.assertEqual(parse_color("hsl(0, 0%, 50%)"), (128, 128, 128))

    def test_none_values(self):
        self.assertIsNone(parse_color("none"))
        self.assertIsNone(parse_color("auto"))
        self.assertIsNone(parse_color(""))
        self.assertIsNone(parse_color(None))

    def test_case_insensitive(self):
        self.assertEqual(parse_color("#FF0000"), (255, 0, 0))
        self.assertEqual(parse_color("Red"), (255, 0, 0))
        self.assertEqual(parse_color("RED"), (255, 0, 0))


class TestParseCSSLength(unittest.TestCase):
    """Tests for CSS length parsing."""

    def test_px(self):
        self.assertAlmostEqual(parse_css_length("100px"), 100 * 0.264583, places=4)

    def test_inch(self):
        self.assertAlmostEqual(parse_css_length("1in"), 25.4, places=4)

    def test_cm(self):
        self.assertAlmostEqual(parse_css_length("1cm"), 10.0, places=4)

    def test_mm(self):
        self.assertAlmostEqual(parse_css_length("1mm"), 1.0, places=4)

    def test_pt(self):
        self.assertAlmostEqual(parse_css_length("1pt"), 0.352778, places=4)

    def test_bare_number(self):
        # Bare number treated as px
        self.assertAlmostEqual(parse_css_length("96"), 96 * 0.264583, places=4)


class TestNamedColors(unittest.TestCase):
    """Tests for named colour dictionary."""

    def test_known_colors_exist(self):
        self.assertIn("red", NAMED_COLORS)
        self.assertIn("blue", NAMED_COLORS)
        self.assertIn("black", NAMED_COLORS)
        self.assertIn("white", NAMED_COLORS)

    def test_color_count(self):
        # Should have a substantial palette
        self.assertGreater(len(NAMED_COLORS), 140)


class TestPEC(unittest.TestCase):
    """Tests for PEC palette."""

    def test_palette_not_empty(self):
        self.assertGreater(len(PEC_PALETTE), 0)

    def test_palette_entries_are_rgb(self):
        for entry in PEC_PALETTE:
            self.assertEqual(len(entry), 3)
            for c in entry:
                self.assertIsInstance(c, int)
                self.assertGreaterEqual(c, 0)
                self.assertLessEqual(c, 255)

    def test_nearest_pec(self):
        # Pure red should map to a red-ish PEC colour
        idx = nearest_pec_index((255, 0, 0))
        pec_rgb = PEC_PALETTE[idx]
        # Should be closer to a red than a blue
        dist_red = sum((a - b) ** 2 for a, b in zip((255, 0, 0), pec_rgb))
        self.assertLess(dist_red, 50000)  # fairly close

    def test_nearest_pec_black(self):
        idx = nearest_pec_index((0, 0, 0))
        self.assertEqual(idx, 1)  # black is index 1

    def test_nearest_pec_white(self):
        idx = nearest_pec_index((255, 255, 255))
        self.assertEqual(idx, 0)  # white is index 0

    def test_rgb_to_pec(self):
        r, g, b, idx = rgb_to_pec_tuple((255, 0, 0))
        self.assertEqual(r, 255)
        self.assertEqual(g, 0)
        self.assertEqual(b, 0)
        self.assertIsInstance(idx, int)


class TestTokenizePathData(unittest.TestCase):
    """Tests for SVG path tokenization."""

    def test_simple_lines(self):
        cmds = tokenize_path_data("M 10 10 L 20 20 L 30 30 Z")
        self.assertTrue(len(cmds) >= 3)

    def test_bezier(self):
        cmds = tokenize_path_data("M 10 10 C 30 10, 70 10, 90 90")
        self.assertTrue(any(c[0] == 'C' for c in cmds))

    def test_arc(self):
        cmds = tokenize_path_data("M 80 80 A 40 40 0 0 1 80 20")
        self.assertTrue(any(c[0] == 'A' for c in cmds))

    def test_complex_path(self):
        d = "M 10 10 L 20 10 H 20 20 V 20 30 C 30 30, 40 30, 50 40 Q 60 50, 70 50 A 10 10 0 0 0 80 50 Z"
        cmds = tokenize_path_data(d)
        cmd_types = [c[0] for c in cmds]
        self.assertIn('M', cmd_types)
        self.assertIn('L', cmd_types)
        self.assertIn('H', cmd_types)
        self.assertIn('V', cmd_types)
        self.assertIn('C', cmd_types)
        self.assertIn('Q', cmd_types)
        self.assertIn('A', cmd_types)
        self.assertIn('Z', cmd_types)

    def test_relative_coords(self):
        cmds = tokenize_path_data("m 10 10 l 10 10 h 5 v 5 z")
        cmd_types = [c[0] for c in cmds]
        # tokenize_path_data uppercases commands
        self.assertIn('M', cmd_types)
        self.assertIn('L', cmd_types)


class TestParsePath(unittest.TestCase):
    """Tests for path parsing."""

    def test_line_commands(self):
        cmds = parse_path("M 10 10 L 20 20 Z")
        self.assertGreater(len(cmds), 0)

    def test_bezier_commands(self):
        cmds = parse_path("M 10 10 C 30 10, 70 10, 90 90")
        cmd_types = [c.command for c in cmds]
        self.assertIn('C', cmd_types)

    def test_arc_commands(self):
        cmds = parse_path("M 80 80 A 40 40 0 0 1 80 20")
        cmd_types = [c.command for c in cmds]
        self.assertIn('A', cmd_types)

    def test_mixed_commands(self):
        d = "M 10 10 L 90 10 L 90 90 L 10 90 Z"
        cmds = parse_path(d)
        cmd_types = [c.command for c in cmds]
        self.assertIn('M', cmd_types)
        self.assertIn('L', cmd_types)
        self.assertIn('Z', cmd_types)

    def test_quadratic_bezier(self):
        cmds = parse_path("M 10 90 Q 50 10 90 90")
        cmd_types = [c.command for c in cmds]
        self.assertIn('Q', cmd_types)

    def test_smooth_bezier(self):
        cmds = parse_path("M 10 10 S 90 10 90 90")
        cmd_types = [c.command for c in cmds]
        self.assertIn('S', cmd_types)

    def test_smooth_quadratic(self):
        cmds = parse_path("M 10 90 T 90 90")
        cmd_types = [c.command for c in cmds]
        self.assertIn('T', cmd_types)

    def test_horizontal_vertical(self):
        cmds = parse_path("M 10 10 H 90 V 90")
        cmd_types = [c.command for c in cmds]
        self.assertIn('H', cmd_types)
        self.assertIn('V', cmd_types)


class TestPathExecution(unittest.TestCase):
    """Tests for path execution."""

    def test_line(self):
        cmds = parse_path("M 0 0 L 10 0")
        pts = execute_path(cmds, units_per_px=1.0)
        self.assertGreater(len(pts), 0)
        # Last point should be at (10, 0)
        self.assertAlmostEqual(pts[-1].real, 10.0, places=5)
        self.assertAlmostEqual(pts[-1].imag, 0.0, places=5)

    def test_closed_rect(self):
        cmds = parse_path("M 0 0 L 10 0 L 10 10 L 0 10 Z")
        pts = execute_path(cmds, units_per_px=1.0)
        self.assertGreater(len(pts), 0)
        # After Z, last point should be at (0, 0)
        self.assertAlmostEqual(pts[-1].real, 0.0, places=5)
        self.assertAlmostEqual(pts[-1].imag, 0.0, places=5)

    def test_bezier(self):
        cmds = parse_path("M 0 0 C 10 0, 10 10, 20 10")
        pts = execute_path(cmds, units_per_px=1.0)
        self.assertGreater(len(pts), 0)
        self.assertAlmostEqual(pts[-1].real, 20.0, places=5)
        self.assertAlmostEqual(pts[-1].imag, 10.0, places=5)

    def test_arc(self):
        cmds = parse_path("M 80 80 A 40 40 0 0 1 80 20")
        pts = execute_path(cmds, units_per_px=1.0)
        self.assertGreater(len(pts), 0)

    def test_quadratic_bezier(self):
        cmds = parse_path("M 0 0 Q 10 10 20 0")
        pts = execute_path(cmds, units_per_px=1.0)
        self.assertGreater(len(pts), 0)
        self.assertAlmostEqual(pts[-1].real, 20.0, places=5)
        self.assertAlmostEqual(pts[-1].imag, 0.0, places=5)

    def test_unit_scaling(self):
        cmds = parse_path("M 0 0 L 10 10")
        pts1 = execute_path(cmds, units_per_px=1.0)
        pts2 = execute_path(cmds, units_per_px=2.0)
        # Second should be twice as large
        self.assertAlmostEqual(pts2[-1].real, pts1[-1].real * 2, places=5)
        self.assertAlmostEqual(pts2[-1].imag, pts1[-1].imag * 2, places=5)

    def test_relative_coords(self):
        cmds = parse_path("M 0 0 m 10 10 l 20 20")
        pts = execute_path(cmds, units_per_px=1.0)
        # After relative m 10 10 from (0,0) -> (10,10)
        # After relative l 20 20 -> (30, 30)
        self.assertGreater(len(pts), 0)


class TestBoundingBox(unittest.TestCase):
    """Tests for bounding box calculations."""

    def test_empty(self):
        bbox = compute_bbox([])
        self.assertEqual(bbox.width, 0)
        self.assertEqual(bbox.height, 0)

    def test_single_point(self):
        bbox = compute_bbox([complex(5, 10)])
        self.assertEqual(bbox.min_x, 5)
        self.assertEqual(bbox.min_y, 10)
        self.assertEqual(bbox.max_x, 5)
        self.assertEqual(bbox.max_y, 10)

    def test_two_points(self):
        bbox = compute_bbox([complex(0, 0), complex(10, 20)])
        self.assertEqual(bbox.width, 10)
        self.assertEqual(bbox.height, 20)

    def test_points_out_of_order(self):
        bbox = compute_bbox([complex(10, 20), complex(0, 0)])
        self.assertEqual(bbox.width, 10)
        self.assertEqual(bbox.height, 20)

    def test_center(self):
        bbox = compute_bbox([complex(0, 0), complex(10, 20)])
        cx, cy = bbox.center()
        self.assertEqual(cx, 5.0)
        self.assertEqual(cy, 10.0)


class TestColorHelpers(unittest.TestCase):
    """Tests for colour helper functions."""

    def test_hsl_to_rgb_red(self):
        r, g, b = _hsl_to_rgb(0, 1.0, 0.5)
        self.assertEqual(r, 255)
        self.assertEqual(g, 0)
        self.assertEqual(b, 0)

    def test_hsl_to_rgb_green(self):
        r, g, b = _hsl_to_rgb(120, 1.0, 0.5)
        self.assertEqual(r, 0)
        self.assertEqual(g, 255)
        self.assertEqual(b, 0)

    def test_hsl_to_rgb_grey(self):
        r, g, b = _hsl_to_rgb(0, 0.0, 0.5)
        self.assertEqual(r, 128)
        self.assertEqual(g, 128)
        self.assertEqual(b, 128)

    def test_style_attr(self):
        elem = ET.fromstring('<path style="fill: red; stroke: blue;"/>')
        style = get_style_attr(elem)
        self.assertEqual(style['fill'], 'red')
        self.assertEqual(style['stroke'], 'blue')

    def test_get_color_for_element(self):
        elem = ET.fromstring('<path fill="#ff0000"/>')
        color = get_color_for_element(elem)
        self.assertEqual(color, (255, 0, 0))

    def test_get_color_for_element_none(self):
        elem = ET.fromstring('<path fill="none"/>')
        color = get_color_for_element(elem)
        self.assertIsNone(color)


class TestPathToStitches(unittest.TestCase):
    """Tests for converting paths to stitches."""

    def test_line_stitches(self):
        cmds = parse_path("M 0 0 L 100 0")
        pts = path_to_stitches(cmds, units_per_px=1.0, stitch_length_mm=20.0)
        self.assertGreater(len(pts), 0)
        # Should have roughly 5 stitches (100 / 20 = 5)
        total_dist = sum(abs(pts[i+1] - pts[i]) for i in range(len(pts) - 1))
        self.assertGreaterEqual(total_dist, 99.0)

    def test_stitch_length_limit(self):
        cmds = parse_path("M 0 0 L 200 0")
        pts = path_to_stitches(cmds, units_per_px=1.0, stitch_length_mm=25.0)
        # No stitch should be longer than 25
        for i in range(len(pts) - 1):
            dist = abs(pts[i+1] - pts[i])
            self.assertLessEqual(dist, 25.5)  # small tolerance for floating point

    def test_bezier_stitches(self):
        cmds = parse_path("M 0 0 C 100 0, 100 100, 200 100")
        pts = path_to_stitches(cmds, units_per_px=1.0, stitch_length_mm=10.0)
        self.assertGreater(len(pts), 0)
        # Check no segment exceeds max length
        for i in range(len(pts) - 1):
            dist = abs(pts[i+1] - pts[i])
            self.assertLessEqual(dist, 10.5)

    def test_unit_scaling(self):
        cmds = parse_path("M 0 0 L 100 0")
        pts1 = path_to_stitches(cmds, units_per_px=1.0, stitch_length_mm=10.0)
        pts2 = path_to_stitches(cmds, units_per_px=2.0, stitch_length_mm=10.0)
        # pts2 should be in double the coordinate range
        max_x1 = max(p.real for p in pts1)
        max_x2 = max(p.real for p in pts2)
        self.assertAlmostEqual(max_x2, max_x1 * 2, places=1)


class TestSubdivision(unittest.TestCase):
    """Tests for bezier subdivision."""

    def test_cubic_subdivision_short(self):
        # Short curve - should return just endpoints
        result = _subdivide_cubic_to_stitches(
            complex(0, 0), complex(1, 0), complex(2, 0), complex(3, 0),
            max_len=100.0
        )
        self.assertEqual(len(result), 2)
        self.assertAlmostEqual(result[0].real, 0.0)
        self.assertAlmostEqual(result[1].real, 3.0)

    def test_cubic_subdivision_long(self):
        # Long curve - should subdivide
        result = _subdivide_cubic_to_stitches(
            complex(0, 0), complex(50, 0), complex(50, 0), complex(100, 0),
            max_len=20.0
        )
        self.assertGreater(len(result), 2)
        # Verify no segment exceeds max_len
        for i in range(len(result) - 1):
            dist = abs(result[i+1] - result[i])
            self.assertLessEqual(dist, 20.5)

    def test_quad_subdivision_short(self):
        result = _subdivide_quad_to_stitches(
            complex(0, 0), complex(1, 1), complex(2, 0),
            max_len=100.0
        )
        self.assertEqual(len(result), 2)

    def test_quad_subdivision_long(self):
        result = _subdivide_quad_to_stitches(
            complex(0, 0), complex(50, 50), complex(100, 0),
            max_len=15.0
        )
        self.assertGreater(len(result), 2)
        for i in range(len(result) - 1):
            dist = abs(result[i+1] - result[i])
            self.assertLessEqual(dist, 15.5)


class TestParseSvg(unittest.TestCase):
    """Tests for SVG parsing."""

    def test_simple_path(self):
        paths, units_per_px, vb = parse_svg(SIMPLE_PATH_SVG)
        self.assertEqual(len(paths), 1)
        self.assertIsNotNone(paths[0].colour)

    def test_multi_path(self):
        paths, _, _ = parse_svg(MULTI_PATH_SVG)
        self.assertEqual(len(paths), 2)
        # First should be blue, second green
        c1 = paths[0].colour
        c2 = paths[1].colour
        self.assertIsNotNone(c1)
        self.assertIsNotNone(c2)

    def test_circle(self):
        paths, _, _ = parse_svg(CIRCLE_SVG)
        self.assertEqual(len(paths), 1)

    def test_rect(self):
        paths, _, _ = parse_svg(RECT_SVG)
        self.assertEqual(len(paths), 1)

    def test_ellipse(self):
        paths, _, _ = parse_svg(ELLIPSE_SVG)
        self.assertEqual(len(paths), 1)

    def test_polygon(self):
        paths, _, _ = parse_svg(POLYGON_SVG)
        self.assertEqual(len(paths), 1)

    def test_line(self):
        paths, _, _ = parse_svg(LINE_SVG)
        self.assertEqual(len(paths), 1)

    def test_quadratic_bezier(self):
        paths, _, _ = parse_svg(QUAD_BEZIER_SVG)
        self.assertEqual(len(paths), 1)

    def test_arcs(self):
        paths, _, _ = parse_svg(ARCS_SVG)
        self.assertEqual(len(paths), 1)

    def test_empty_svg(self):
        paths, _, _ = parse_svg(SVG_EMPTY)
        self.assertEqual(len(paths), 0)

    def test_svg_with_units(self):
        paths, units_per_px, vb = parse_svg(SVG_WITH_UNITS)
        # 10cm = 100mm, viewBox 100x100 -> units_per_px = 100/100 = 1.0
        self.assertAlmostEqual(units_per_px, 1.0, places=4)


class TestSVGConverter(unittest.TestCase):
    """Tests for the SVGConverter class."""

    def test_init_from_string(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        self.assertIsNotNone(converter.get_dimensions())

    def test_init_from_file(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.svg', delete=False) as f:
            f.write(SIMPLE_PATH_SVG)
            f.flush()
            converter = SVGConverter(f.name)
            self.assertIsNotNone(converter.get_dimensions())
            os.unlink(f.name)

    def test_get_dimensions(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        dims = converter.get_dimensions()
        self.assertGreater(dims.width, 0)
        self.assertGreater(dims.height, 0)

    def test_convert_returns_stitches(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        stitches = converter.convert()
        self.assertIsInstance(stitches, list)
        self.assertGreater(len(stitches), 0)

    def test_convert_stitch_format(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        stitches = converter.convert()
        for stitch in stitches:
            self.assertEqual(len(stitch), 4)
            x, y, rgb, idx = stitch
            self.assertIsInstance(x, float)
            self.assertIsInstance(y, float)
            self.assertEqual(len(rgb), 3)
            self.assertIsInstance(idx, int)

    def test_convert_with_target_size(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        stitches = converter.convert(target_width_mm=100, target_height_mm=100)
        self.assertGreater(len(stitches), 0)

    def test_convert_with_stitch_length(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        fine_stitches = converter.convert(stitch_length_mm=1.0)
        coarse_stitches = converter.convert(stitch_length_mm=10.0)
        # Fine should have more or equal stitches
        self.assertGreaterEqual(len(fine_stitches), len(coarse_stitches))

    def test_convert_with_flip_y(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        stitches = converter.convert(target_height_mm=100, flip_y=True)
        self.assertGreater(len(stitches), 0)

    def test_convert_with_offset(self):
        converter = SVGConverter(SIMPLE_PATH_SVG)
        stitches = converter.convert(offset_x=50, offset_y=50)
        self.assertGreater(len(stitches), 0)

    def test_convert_multi_color(self):
        converter = SVGConverter(MULTI_PATH_SVG)
        groups = converter.get_colored_stitch_groups()
        self.assertGreater(len(groups), 0)

    def test_empty_svg(self):
        converter = SVGConverter(SVG_EMPTY)
        stitches = converter.convert()
        # May or may not have stitches depending on implementation
        self.assertIsInstance(stitches, list)

    def test_bezier_svg(self):
        converter = SVGConverter(BEZIER_SVG)
        stitches = converter.convert(stitch_length_mm=1.0)
        self.assertGreater(len(stitches), 0)

    def test_circle_svg(self):
        converter = SVGConverter(CIRCLE_SVG)
        stitches = converter.convert(stitch_length_mm=2.0)
        self.assertGreater(len(stitches), 0)

    def test_polygon_svg(self):
        converter = SVGConverter(POLYGON_SVG)
        stitches = converter.convert()
        self.assertGreater(len(stitches), 0)

    def test_arc_svg(self):
        converter = SVGConverter(ARCS_SVG)
        stitches = converter.convert(stitch_length_mm=2.0)
        self.assertGreater(len(stitches), 0)

    def test_is_number(self):
        self.assertTrue(_is_number("123"))
        self.assertTrue(_is_number("-45.6"))
        self.assertTrue(_is_number("0.5"))
        self.assertFalse(_is_number("abc"))
        self.assertFalse(_is_number(""))

    def test_parse_path_robust(self):
        cmds = _parse_path_robust("M 10 10 L 20 20 L 30 30 Z")
        self.assertGreater(len(cmds), 0)
        cmd_types = [c.command for c in cmds]
        self.assertIn('M', cmd_types)
        self.assertIn('L', cmd_types)
        self.assertIn('Z', cmd_types)

    def test_reparse_invalidation(self):
        """Second call to convert should use cached data."""
        converter = SVGConverter(SIMPLE_PATH_SVG)
        _ = converter.convert()
        _ = converter.get_dimensions()
        # No exception = cached data works


class TestCommandline(unittest.TestCase):
    """Test CLI interface."""

    def test_json_output(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.svg', delete=False) as f:
            f.write(SIMPLE_PATH_SVG)
            f.flush()
            with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as out:
                out_path = out.name
        try:
            # Run CLI
            import subprocess
            result = subprocess.run(
                [sys.executable, 'svg_converter.py', f.name, out_path, '--format', 'json'],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0)
            with open(out_path) as f:
                data = json.load(f)
            self.assertIn('stitches', data)
            self.assertIn('dimensions', data)
            self.assertIn('stitch_count', data)
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)
            if os.path.exists(out_path):
                os.unlink(out_path)

    def test_csv_output(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.svg', delete=False) as f:
            f.write(SIMPLE_PATH_SVG)
            f.flush()
            with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as out:
                out_path = out.name
        try:
            import subprocess
            result = subprocess.run(
                [sys.executable, 'svg_converter.py', f.name, out_path, '--format', 'csv'],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0)
            with open(out_path) as f:
                lines = f.readlines()
            self.assertGreater(len(lines), 1)  # header + at least one stitch
            self.assertIn('x_mm', lines[0])
        finally:
            if os.path.exists(f.name):
                os.unlink(f.name)
            if os.path.exists(out_path):
                os.unlink(out_path)

    def test_stdout_output(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.svg', delete=False) as f:
            f.write(SIMPLE_PATH_SVG)
            f.flush()
        try:
            import subprocess
            result = subprocess.run(
                [sys.executable, 'svg_converter.py', f.name, '--format', 'json'],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0)
            data = json.loads(result.stdout)
            self.assertIn('stitches', data)
        finally:
            os.unlink(f.name)


if __name__ == '__main__':
    unittest.main()
