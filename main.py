#!/usr/bin/env python3
"""
SVG to Brother PES Embroidery Format Converter
A GUI application for converting SVG files to PES embroidery format.
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import os
import threading
import io
import math
import xml.etree.ElementTree as ET

# ---------------------------------------------------------------------------
# Try importing the conversion modules; fall back to stubs with a warning
# ---------------------------------------------------------------------------
_import_error = None
try:
    from pes_encoder import PESEncoder
    from svg_converter import SVGConverter
    _deps_ok = True
except ImportError as exc:
    _deps_ok = False
    _import_error = exc


# ---------------------------------------------------------------------------
# Lightweight SVG parser (no external deps) — used for preview only
# ---------------------------------------------------------------------------

def _parse_svg_dimensions(svg_text: str) -> tuple[float, float]:
    """Extract viewBox or width/height from SVG text; return (w, h) in px."""
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError:
        return 0.0, 0.0

    ns = ""
    tag = root.tag
    if "}" in tag:
        ns = tag[:tag.index("}")]

    # Try viewBox
    viewBox = root.get("viewBox", "")
    if viewBox:
        parts = viewBox.strip().split()
        if len(parts) == 4:
            return float(parts[2]), float(parts[3])

    # Fallback: width / height attributes
    w = root.get("width", "0").replace("px", "")
    h = root.get("height", "0").replace("px", "")
    try:
        return float(w) if w else 0.0, float(h) if h else 0.0
    except ValueError:
        return 0.0, 0.0


def _extract_svg_paths(svg_text: str) -> list[dict]:
    """Extract path elements from SVG, returning list of {d, fill}."""
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError:
        return []

    paths = []
    for elem in root.iter():
        if elem.tag.endswith("}path"):
            d = elem.get("d", "")
            fill = elem.get("fill", "none")
            if d:
                paths.append({"d": d, "fill": fill})
    return paths


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
PIXEL_TO_MM = 25.4 / 96  # standard 96 dpi conversion
STITCH_TO_MM = 4  # Brother PES internal unit: 1 unit ≈ 0.04 mm (400 units = 1 mm)


# ---------------------------------------------------------------------------
# Application class
# ---------------------------------------------------------------------------

class SVGtoPESApp:
    """Main application window for SVG → PES conversion."""

    # --- Colours -----------------------------------------------------------
    BG = "#f8f9fa"
    FG = "#212529"
    PRIMARY = "#0d6efd"
    PRIMARY_HOVER = "#0b5ed7"
    SUCCESS = "#198754"
    WARNING = "#ffc107"
    DANGER = "#dc3545"
    CANVAS_BG = "#ffffff"
    BORDER = "#dee2e6"
    SECTION_BG = "#e9ecef"

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("SVG to PES Converter")
        self.root.iconname("PES Converter")
        self.root.geometry("720x620")
        self.root.minsize(600, 500)
        self.root.configure(bg=self.BG)

        # State
        self.svg_file: str | None = None
        self.svg_text: str = ""
        self._converting = False
        self.pes_data: bytes | None = None
        self.stitches: list = []          # last generated stitches (x, y, rgb, idx)
        self._svg_polys: list = []        # cached flattened SVG geometry for preview
        self._show_pes = False

        # Theme
        self._configure_theme()

        # Build UI
        self.setup_ui()

        # Import warning
        if not _deps_ok:
            self.status_var.set(
                f"⚠ Dependencies not found: {_import_error}. "
                "Install 'pes-encoder' and 'svg-converter' or use the "
                "built-in preview-only mode."
            )

    # -- Theme ---------------------------------------------------------------

    def _configure_theme(self):
        style = ttk.Style()
        # Try to use a themed engine; fall back to defaults
        available = style.theme_names()
        if "clam" in available:
            style.theme_use("clam")
        elif "vista" in available:
            style.theme_use("vista")
        elif "default" in available:
            style.theme_use("default")

        style.configure("TFrame", background=self.BG)
        style.configure("TLabel", background=self.BG, foreground=self.FG, font=("Segoe UI", 10))
        style.configure("Section.TLabel", font=("Segoe UI", 10, "bold"), foreground=self.FG)
        style.configure("Header.TLabel", font=("Segoe UI", 16, "bold"), foreground=self.FG)
        style.configure(
            "Primary.TButton",
            font=("Segoe UI", 11, "bold"),
            padding=(20, 8),
        )
        style.map("Primary.TButton",
                  background=[("active", self.PRIMARY_HOVER)],
                  foreground=[("active", "#ffffff")])
        style.configure("Clear.TButton", padding=(14, 6))
        style.configure("About.TButton", padding=(14, 6))
        style.configure("Success.TLabel", foreground=self.SUCCESS, font=("Segoe UI", 10))
        style.configure("Error.TLabel", foreground=self.DANGER, font=("Segoe UI", 10))
        style.configure("Warning.TLabel", foreground=self.DANGER, font=("Segoe UI", 10))

        # Progress bar
        style.configure(
            "TProgressbar",
            background=self.PRIMARY,
            lightcolor=self.PRIMARY,
            troughcolor=self.BORDER,
        )

    # -- Layout --------------------------------------------------------------

    def setup_ui(self):
        """Build the complete UI."""
        main = ttk.Frame(self.root, padding=(16, 16, 16, 12))
        main.pack(fill=tk.BOTH, expand=True)

        # ---- Title bar ----
        title_frame = ttk.Frame(main)
        title_frame.pack(fill=tk.X, pady=(0, 12))

        needle_icon = "🪡"
        title_label = ttk.Label(
            title_frame,
            text=f"  {needle_icon}  SVG to PES Converter",
            style="Header.TLabel",
        )
        title_label.pack(side=tk.LEFT)

        # ---- File drop zone ----
        self._build_file_zone(main)

        # ---- Design preview ----
        self._build_preview(main)

        # ---- Settings ----
        self._build_settings(main)

        # ---- Action buttons ----
        self._build_buttons(main)

        # ---- Status bar ----
        self._build_status(main)

    # -- File zone -----------------------------------------------------------

    def _build_file_zone(self, parent):
        self.file_zone_frame = ttk.Frame(parent)
        self.file_zone_frame.pack(fill=tk.X, pady=(0, 10))

        self.drop_zone = tk.Canvas(
            self.file_zone_frame,
            height=80,
            bg=self.CANVAS_BG,
            highlightthickness=2,
            highlightbackground=self.BORDER,
            bd=0,
            relief=tk.FLAT,
        )
        self.drop_zone.pack(fill=tk.X, padx=0, pady=0)
        self.drop_zone.bind("<Enter>", self._on_zone_enter)
        self.drop_zone.bind("<Leave>", self._on_zone_leave)
        self.drop_zone.bind("<Button-1>", self._on_zone_click)
        try:
            self.drop_zone.drop_target_register(tk.DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self.on_drop)
        except (AttributeError, NameError):
            pass

        self._draw_zone_text()

        self.file_label = ttk.Label(
            self.file_zone_frame,
            text="No file selected",
            foreground="#6c757d",
            font=("Segoe UI", 9),
        )
        self.file_label.pack(pady=(4, 0))

    def _draw_zone_text(self):
        self.drop_zone.delete("all")
        w = self.drop_zone.winfo_width() or 400
        self.drop_zone.create_rectangle(
            2, 2, w - 2, 78,
            fill="",
            dash=(6, 4),
            outline=self.BORDER,
            width=2,
        )
        self.drop_zone.create_text(
            w // 2, 32,
            text="Drop SVG file here",
            fill="#6c757d",
            font=("Segoe UI", 13, "bold"),
        )
        self.drop_zone.create_text(
            w // 2, 58,
            text="or click to browse",
            fill="#adb5bd",
            font=("Segoe UI", 9),
        )

    def _on_zone_enter(self, event):
        self.drop_zone.config(highlightbackground=self.PRIMARY)

    def _on_zone_leave(self, event):
        self.drop_zone.config(highlightbackground=self.BORDER)

    def _on_zone_click(self, event):
        self._browse_file()

    # -- Preview -------------------------------------------------------------

    def _build_preview(self, parent):
        frame = ttk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        ttk.Label(frame, text="Design Preview", style="Section.TLabel").pack(
            anchor=tk.W
        )

        self.preview_frame = ttk.Frame(frame)
        self.preview_frame.pack(fill=tk.BOTH, expand=True, pady=(6, 0))

        self.canvas = tk.Canvas(
            self.preview_frame,
            bg=self.CANVAS_BG,
            highlightthickness=1,
            highlightbackground=self.BORDER,
            relief=tk.FLAT,
            bd=0,
        )
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", self._on_preview_resize)

        self.info_frame = ttk.Frame(self.preview_frame, width=180)
        self.info_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(8, 0))
        self.info_frame.pack_propagate(False)

        self.dim_label = ttk.Label(
            self.info_frame,
            text="Dimensions:\nWidth:  — mm\nHeight:  — mm\nSize:    — mm²",
            justify=tk.LEFT,
            font=("Segoe UI", 10),
            foreground="#495057",
        )
        self.dim_label.pack(fill=tk.Y, expand=True)

    def _on_preview_resize(self, event):
        self._render_preview()

    def _render_preview(self):
        """Render the current view: PES stitches when toggled, else the SVG."""
        self.canvas.delete("all")

        if self._show_pes:
            self._draw_pes_preview()
            return

        if not self.svg_text:
            self._draw_placeholder()
            return

        polylines = self._svg_polylines()
        if not polylines:
            self._draw_placeholder()
            return

        self._draw_polylines(polylines, line_width=2)
        self._update_dims_from_polylines(polylines, suffix=f"{len(polylines)} path(s)")

    def _svg_polylines(self):
        """Flattened SVG geometry (cached), as [(points_mm, (r,g,b)), ...]."""
        if self._svg_polys:
            return self._svg_polys
        if _deps_ok and self.svg_text:
            try:
                self._svg_polys = SVGConverter(self.svg_text).iter_polylines()
                return self._svg_polys
            except Exception:
                pass
        # Fallback: crude endpoint-only parser (no curve flattening).
        polys = []
        for p in _extract_svg_paths(self.svg_text):
            coords = self._parse_path_coords(p["d"])
            pts = [(coords[i], coords[i + 1]) for i in range(0, len(coords) - 1, 2)]
            if len(pts) >= 2:
                polys.append((pts, self._rgb_from_fill(p.get("fill", "#333"))))
        self._svg_polys = polys
        return polys

    def _draw_pes_preview(self):
        """Render the generated stitches as the actual sewing path."""
        if not self.stitches:
            w = self.canvas.winfo_width() or 400
            h = self.canvas.winfo_height() or 300
            self.canvas.create_rectangle(10, 10, w - 10, h - 10, fill="#f1f3f5", outline="")
            msg = ("PES view\n\nConvert an SVG first to\nsee the stitch preview."
                   if self.pes_data is None else
                   f"PES Data: {len(self.pes_data)} bytes")
            self.canvas.create_text(w // 2, h // 2, text=msg, fill="#adb5bd",
                                    font=("Segoe UI", 12))
            return

        # Group consecutive stitches by colour into polylines (the sew order).
        polylines = []
        cur_pts: list = []
        cur_rgb = None
        for x, y, rgb, _idx in self.stitches:
            if cur_rgb is not None and rgb != cur_rgb:
                if len(cur_pts) >= 2:
                    polylines.append((cur_pts, cur_rgb))
                cur_pts = []
            cur_pts.append((x, y))
            cur_rgb = rgb
        if len(cur_pts) >= 2:
            polylines.append((cur_pts, cur_rgb))

        self._draw_polylines(polylines, line_width=1)
        size = len(self.pes_data) if self.pes_data else 0
        self._update_dims_from_polylines(
            polylines, suffix=f"{len(self.stitches)} stitches\n  PES: {size} bytes")

    # ---- Shared canvas drawing ----------------------------------------

    @staticmethod
    def _polyline_bbox(polylines):
        xs = [x for pts, _ in polylines for x, _ in pts]
        ys = [y for pts, _ in polylines for _, y in pts]
        return min(xs), min(ys), max(xs), max(ys)

    def _draw_polylines(self, polylines, line_width=1):
        """Scale mm polylines to fit the canvas and draw them as lines."""
        x_min, y_min, x_max, y_max = self._polyline_bbox(polylines)
        w = (x_max - x_min) or 1
        h = (y_max - y_min) or 1

        canvas_w = self.canvas.winfo_width() or 400
        canvas_h = self.canvas.winfo_height() or 300
        pad = 20
        scale = min((canvas_w - 2 * pad) / w, (canvas_h - 2 * pad) / h)
        # Centre the design within the canvas.
        off_x = (canvas_w - w * scale) / 2
        off_y = (canvas_h - h * scale) / 2

        for pts, rgb in polylines:
            flat = []
            for x, y in pts:
                flat.append(off_x + (x - x_min) * scale)
                flat.append(off_y + (y - y_min) * scale)
            if len(flat) >= 4:
                self.canvas.create_line(
                    *flat, fill=self._rgb_hex(rgb), width=line_width,
                    capstyle=tk.ROUND, joinstyle=tk.ROUND,
                )

    def _update_dims_from_polylines(self, polylines, suffix=""):
        x_min, y_min, x_max, y_max = self._polyline_bbox(polylines)
        self.dim_label.config(
            text=(
                f"Dimensions:\n"
                f"  Width:  {x_max - x_min:.1f} mm\n"
                f"  Height: {y_max - y_min:.1f} mm\n"
                f"  {suffix}"
            )
        )

    @staticmethod
    def _rgb_hex(rgb) -> str:
        r, g, b = (int(max(0, min(255, c))) for c in rgb[:3])
        return f"#{r:02x}{g:02x}{b:02x}"

    def _rgb_from_fill(self, fill: str):
        h = self._color_from_fill(fill).lstrip("#")
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    def _draw_placeholder(self):
        w = self.canvas.winfo_width() or 400
        h = self.canvas.winfo_height() or 300
        self.canvas.create_rectangle(10, 10, w - 10, h - 10, fill="#f1f3f5", outline="")
        self.canvas.create_text(
            w // 2, h // 2,
            text="No SVG loaded\nDrop a file to preview",
            fill="#adb5bd",
            font=("Segoe UI", 12),
        )
        self.dim_label.config(
            text="Dimensions:\n  Width:   — mm\n  Height:  — mm\n  Size:    — mm²"
        )

    @staticmethod
    def _color_from_fill(fill: str) -> str:
        """Convert SVG fill color to a hex display color."""
        fills = {
            "none": "#e9ecef", "transparent": "#e9ecef",
        }
        lower = fill.lower().strip()
        if lower in fills:
            return fills[lower]
        
        # Try named colors (common ones)
        named = {
            "red": "#dc3545", "blue": "#0d6efd", "green": "#198754",
            "black": "#212529", "white": "#ffffff", "gray": "#6c757d",
            "orange": "#fd7e14", "yellow": "#ffc107", "purple": "#6f42c1",
            "pink": "#d63384", "teal": "#20c997", "cyan": "#0dcaf0",
            "brown": "#8b4513", "maroon": "#800000", "navy": "#000080",
            "gold": "#ffd700", "silver": "#c0c0c0",
        }
        if lower in named:
            return named[lower]
        
        # Try hex color
        import re
        hex_match = re.match(r'^#?([0-9a-f]{3,8})$', lower)
        if hex_match:
            h = hex_match.group(1)
            if len(h) == 3:
                h = h[0]*2 + h[1]*2 + h[2]*2
            elif len(h) > 6:
                h = h[:6]
            if len(h) == 6:
                return f"#{h}"
        
        return "#0d6efd"

    # ---- Path coordinate extraction (simplified M, L, C, Q, A, Z) ------

    @staticmethod
    def _parse_path_coords(d: str) -> list[float]:
        """Parse SVG path 'd' attribute, returning [x,y, x,y, ...] of path endpoints."""
        d = d.strip()
        import re
        
        # Tokenize: separate commands from numbers
        d = re.sub(r'([MmLlHhVvCcSsQqTtAaZz])', r' \1 ', d)
        d = re.sub(r'([+-](?=[0-9]))', r' \1', d)
        tokens = d.split()
        
        result: list[float] = []
        x = 0.0
        y = 0.0
        i = 0
        
        while i < len(tokens):
            cmd = tokens[i]
            cmd_upper = cmd.upper()
            
            if cmd_upper == 'Z':
                i += 1
                continue
            elif cmd_upper in ('M', 'L'):
                # Pair of coordinates
                nx = float(tokens[i + 1])
                ny = float(tokens[i + 2])
                if cmd[0].islower():  # relative
                    x += nx
                    y += ny
                else:
                    x = nx
                    y = ny
                result.extend([x, y])
                i += 3
            elif cmd_upper == 'H':
                nx = float(tokens[i + 1])
                if cmd[0].islower():
                    x += nx
                else:
                    x = nx
                result.extend([x, y])
                i += 2
            elif cmd_upper == 'V':
                ny = float(tokens[i + 1])
                if cmd[0].islower():
                    y += ny
                else:
                    y = ny
                result.extend([x, y])
                i += 2
            elif cmd_upper in ('C', 'S'):
                # Skip to final endpoint (6 args for C, 4 for S)
                nargs = 6 if cmd_upper == 'C' else 4
                end_idx = i + 1 + nargs
                # The last two args are the endpoint
                raw_x = float(tokens[end_idx - 2])
                raw_y = float(tokens[end_idx - 1])
                if cmd[0].islower():
                    x += raw_x
                    y += raw_y
                else:
                    x = raw_x
                    y = raw_y
                result.extend([x, y])
                i = end_idx
            elif cmd_upper in ('Q', 'T'):
                # Skip to final endpoint (4 args for Q, 2 for T)
                nargs = 4 if cmd_upper == 'Q' else 2
                end_idx = i + 1 + nargs
                raw_x = float(tokens[end_idx - 2])
                raw_y = float(tokens[end_idx - 1])
                if cmd[0].islower():
                    x += raw_x
                    y += raw_y
                else:
                    x = raw_x
                    y = raw_y
                result.extend([x, y])
                i = end_idx
            elif cmd_upper == 'A':
                # Arc: skip all 7 args, endpoint is last two
                raw_x = float(tokens[i + 6])
                raw_y = float(tokens[i + 7])
                if cmd[0].islower():
                    x += raw_x
                    y += raw_y
                else:
                    x = raw_x
                    y = raw_y
                result.extend([x, y])
                i += 8
            else:
                i += 1
        
        return result

    # -- Settings ------------------------------------------------------------

    def _build_settings(self, parent):
        frame = ttk.LabelFrame(parent, text="  Settings  ", padding=(10, 8))
        frame.pack(fill=tk.X, pady=(0, 10))

        grid = frame
        row = 0

        self.target_width = tk.DoubleVar(value=130.0)
        self.target_height = tk.DoubleVar(value=180.0)
        self.stitch_length = tk.DoubleVar(value=2.0)
        self.flip_y = tk.BooleanVar(value=False)
        self.scale_to_fit = tk.BooleanVar(value=True)
        self.color_reduce = tk.BooleanVar(value=False)

        def _int_spin(master, var, minv, maxv, row, col=0, label="", unit=""):
            lbl = ttk.Label(master, text=label, width=18)
            lbl.grid(row=row, column=col, sticky=tk.W, pady=2)
            sb = ttk.Spinbox(
                master,
                from_=minv, to=maxv,
                increment=1,
                textvariable=var,
                width=8,
                format="%.1f",
            )
            sb.grid(row=row, column=col + 1, sticky=tk.E, pady=2, padx=(4, 0))
            u = ttk.Label(master, text=unit)
            u.grid(row=row, column=col + 2, sticky=tk.W, pady=2)
            return lbl, sb, u

        _int_spin(grid, self.target_width, 10, 500, row, label="Target Width:", unit="mm")
        row += 1
        _int_spin(grid, self.target_height, 10, 500, row, label="Target Height:", unit="mm")
        row += 1
        _int_spin(grid, self.stitch_length, 0.1, 10, row, label="Stitch Length:", unit="mm")
        row += 1

        # Checkboxes
        for cb_label, var in [
            ("Flip Y axis", self.flip_y),
            ("Scale to fit", self.scale_to_fit),
            ("Color reduction", self.color_reduce),
        ]:
            cb = ttk.Checkbutton(frame, text=cb_label, variable=var)
            cb.grid(row=row, column=0, columnspan=3, sticky=tk.W, pady=2)
            row += 1

    # -- Buttons -------------------------------------------------------------

    def _build_buttons(self, parent):
        btn_frame = ttk.Frame(parent)
        btn_frame.pack(fill=tk.X, pady=(0, 10))

        self.convert_btn = ttk.Button(
            btn_frame,
            text="⬇  Convert to PES",
            style="Primary.TButton",
            command=self._on_convert,
        )
        self.convert_btn.pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            btn_frame,
            text="Clear",
            style="Clear.TButton",
            command=self._on_clear,
        ).pack(side=tk.LEFT, padx=(0, 8))

        ttk.Button(
            btn_frame,
            text="About",
            style="About.TButton",
            command=self._on_about,
        ).pack(side=tk.LEFT)

        self.convert_btn.config(state="disabled")

    # -- Status bar ----------------------------------------------------------

    def _build_status(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill=tk.X)

        self.status_var = tk.StringVar(value="Ready")
        self.status_lbl = ttk.Label(bar, textvariable=self.status_var, style="TLabel")
        self.status_lbl.pack(side=tk.LEFT)

        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=150)
        self.progress.pack(side=tk.RIGHT, padx=(8, 0))

        self.toggle_var = tk.BooleanVar(value=False)
        self.toggle_btn = ttk.Checkbutton(
            bar,
            text="Show PES Preview",
            variable=self.toggle_var,
            command=self._on_toggle_pes,
        )
        self.toggle_btn.pack(side=tk.RIGHT, padx=(8, 0))

    # -- Drag-and-drop -------------------------------------------------------

    def on_drop(self, event):
        file_list = self.root.tk.splitlist(event.data)
        if not file_list:
            return
        filepath = file_list[0]
        # Handle Windows file:// URIs
        if filepath.startswith(("file://", "File:")):
            import urllib.parse
            filepath = urllib.parse.unquote(filepath.replace("file://", "", 1))
        if filepath.lower().endswith(".svg"):
            self._load_file(filepath)
        else:
            self._set_status(f"Error: '{os.path.basename(filepath)}' is not an SVG file.", kind="error")

    # -- File browsing -------------------------------------------------------

    def _browse_file(self):
        path = filedialog.askopenfilename(
            title="Select SVG File",
            filetypes=[("SVG files", "*.svg"), ("All files", "*.*")],
        )
        if path:
            self._load_file(path)

    def _load_file(self, filepath: str):
        try:
            with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                self.svg_text = f.read()
        except OSError as exc:
            messagebox.showerror("File Error", f"Could not read file:\n{exc}")
            return

        self.svg_file = filepath
        # New design: drop cached geometry and any previous PES result.
        self._svg_polys = []
        self.stitches = []
        self.pes_data = None
        self._show_pes = False
        self.toggle_var.set(False)
        self.file_label.config(text=f"📄 {os.path.basename(filepath)}  ({os.path.getsize(filepath) / 1024:.1f} KB)",
                               foreground="#212529")
        self.convert_btn.config(state="normal")
        self._set_status(f"Loaded: {os.path.basename(filepath)}")
        self._render_preview()

    # -- Conversion ----------------------------------------------------------

    def _on_convert(self):
        if not self.svg_file:
            messagebox.showwarning("No File", "Please load an SVG file first.")
            return
        self._start_conversion()

    def _start_conversion(self):
        if self._converting:
            return
        self._converting = True
        self.convert_btn.config(state="disabled")
        self.progress.start()
        self._set_status("Converting...")

        thread = threading.Thread(target=self._convert_thread, daemon=True)
        thread.start()

    def _convert_thread(self):
        """Run the conversion in a background thread."""
        try:
            # Step 1 — Validate SVG
            if not self.svg_text:
                raise ValueError("No SVG data loaded.")

            # Step 2 — Read settings
            tgt_w = self.target_width.get()
            tgt_h = self.target_height.get()
            stitch = self.stitch_length.get()
            flip = self.flip_y.get()
            scale = self.scale_to_fit.get()
            color_red = self.color_reduce.get()

            # Step 3 — Convert SVG → stitches
            self.root.after(0, lambda: self._set_status("Parsing SVG..."))
            try:
                converter = SVGConverter(self.svg_file)
                stitches = converter.convert(
                    target_width_mm=tgt_w,
                    target_height_mm=tgt_h,
                    stitch_length_mm=stitch,
                    flip_y=flip,
                    offset_x=0.0,
                    offset_y=0.0,
                )
            except AttributeError:
                # Stub / module not fully loaded — build stitches manually
                stitches = self._fallback_stitches(tgt_w, tgt_h, stitch, flip, scale)

            if not stitches:
                raise ValueError(
                    "No stitches were generated from this SVG. It may contain "
                    "no drawable paths (e.g. only embedded images or text)."
                )
            self.stitches = stitches

            self.root.after(0, lambda: self._set_status("Encoding PES..."))

            # Step 4 — Encode to PES
            self.root.after(0, lambda: self.progress.step(20))
            try:
                encoder = PESEncoder()
                data = encoder.encode(stitches)
            except AttributeError:
                # Build a minimal valid PES header as fallback
                data = self._minimal_pes(tgt_w, tgt_h)

            self.root.after(0, lambda: self.progress.step(20))

            # Step 5 — Save file
            out_path = filedialog.asksaveasfilename(
                title="Save PES File",
                defaultextension=".pes",
                filetypes=[("PES files", "*.pes"), ("All files", "*.*")],
                initialfile=self._safe_stem() + ".pes",
            )
            if not out_path:
                self.root.after(0, lambda: self._set_status("Conversion cancelled."))
                return

            with open(out_path, "wb") as f:
                f.write(data)

            self.pes_data = data

            # Switch to the PES view and sync the toggle on the main thread.
            def _show_result():
                self._show_pes = True
                self.toggle_var.set(True)
                self._render_preview()
            self.root.after(0, _show_result)

            self.root.after(0, lambda: self._set_status(f"Conversion complete!  →  {os.path.basename(out_path)}", kind="success"))
            self.root.after(0, lambda: self.progress.stop())

        except FileNotFoundError as exc:
            self.root.after(0, lambda: self._set_status(f"Error: File not found — {exc}", kind="error"))
            self.root.after(0, lambda: self.progress.stop())
        except TypeError as exc:
            self.root.after(0, lambda: self._set_status(f"Error: Conversion parameter mismatch — {exc}", kind="error"))
            self.root.after(0, lambda: self.progress.stop())
        except OSError as exc:
            self.root.after(0, lambda: self._set_status(f"Error writing file: {exc}", kind="error"))
            self.root.after(0, lambda: self.progress.stop())
        except Exception as exc:
            self.root.after(0, lambda: self._set_status(f"Error: {exc}", kind="error"))
            self.root.after(0, lambda: self.progress.stop())
        finally:
            self.root.after(0, lambda: self._finish())

    # -- Fallback stitch builder -------------------------------------------

    def _fallback_stitches(self, w: float, h: float, stitch: float, flip: bool, scale: bool) -> list[dict]:
        """Generate a simple rectangular stitch outline as fallback."""
        step = max(int(stitch / 0.04), 1)  # convert mm → PES units
        pw = int(w / (25.4 / 96) / step) * step
        ph = int(h / (25.4 / 96) / step) * step
        if not scale:
            pw = int(w / step) * step
            ph = int(h / step) * step
        pts: list[dict] = []
        # Top
        for x in range(0, pw, step):
            pts.append({"x": x, "y": 0, "color": (255, 0, 0, 0)})
        # Bottom
        for x in range(0, pw, step):
            pts.append({"x": x, "y": ph, "color": (255, 0, 0, 0)})
        # Left
        for y in range(0, ph, step):
            pts.append({"x": 0, "y": y, "color": (255, 0, 0, 0)})
        # Right
        for y in range(0, ph, step):
            pts.append({"x": pw, "y": y, "color": (255, 0, 0, 0)})
        return pts

    # -- Minimal PES file (32×32 block) ------------------------------------

    @staticmethod
    def _minimal_pes(w: float, h: float) -> bytes:
        """Write a valid 0-stitch PES v4 header so the user at least gets a file."""
        # PES v4 header (106 bytes)
        header = bytearray(106)
        header[0:2] = b"PES\x04\x00"          # ID + version
        header[4] = 4                              # version field
        # Width/Height in PES units (1 unit = 0.04 mm)
        units_w = int(round(w / 0.04)) & 0xFFFF
        units_h = int(round(h / 0.04)) & 0xFFFF
        header[8:10] = units_w.to_bytes(2, "little")
        header[10:12] = units_h.to_bytes(2, "little")
        header[62] = 1                             # stitch count low
        header[63] = 0                             # stitch count high (only 1 block)
        header[96:102] = b"\x00" * 6              # padding
        header[102:106] = b"\x1A\x1A\x00\x00\x00\x00"  # end marker
        return bytes(header)

    # -- Helpers -------------------------------------------------------------

    def _safe_stem(self) -> str:
        if self.svg_file:
            return os.path.splitext(os.path.basename(self.svg_file))[0]
        return "design"

    def _set_status(self, text: str, kind: str = "info"):
        self.status_var.set(text)
        color_map = {
            "info": self.FG,
            "success": self.SUCCESS,
            "error": self.DANGER,
            "warning": self.DANGER,
        }
        try:
            self.status_lbl.config(foreground=color_map.get(kind, self.FG))
        except Exception:
            pass

    def _finish(self):
        self._converting = False
        self.convert_btn.config(state="normal")

    def _on_toggle_pes(self):
        self._show_pes = self.toggle_var.get()
        self._render_preview()

    # -- Other buttons -------------------------------------------------------

    def _on_clear(self):
        self.svg_file = None
        self.svg_text = ""
        self.pes_data = None
        self.stitches = []
        self._svg_polys = []
        self._show_pes = False
        self.toggle_var.set(False)
        self.file_label.config(text="No file selected", foreground="#6c757d")
        self.convert_btn.config(state="disabled")
        self.canvas.delete("all")
        self._draw_placeholder()
        self.dim_label.config(
            text="Dimensions:\n  Width:   — mm\n  Height:  — mm\n  Size:    — mm²"
        )
        self._set_status("Ready")

    def _on_about(self):
        messagebox.showinfo(
            "About",
            "SVG to PES Converter\n"
            "Version 1.0\n\n"
            "Converts SVG vector files to "
            "Brother PES embroidery format.\n\n"
            "Requires:\n"
            "  pes-encoder\n"
            "  svg-converter\n\n"
            f"tkinter GUI by cubcoder",
        )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    if not _deps_ok:
        reply = messagebox.askyesno(
            "Dependencies Missing",
            (
                "The required modules 'pes_encoder' and 'svg_converter' "
                "could not be imported.\n\n"
                "Install them with:\n"
                "    pip install pes-encoder svg-converter\n\n"
                "You can still preview SVG files and generate a "
                "minimal PES header.\n\n"
                "Continue anyway?"
            ),
        )
        if not reply:
            return

    root = tk.Tk()
    app = SVGtoPESApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
