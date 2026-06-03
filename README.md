# SVG to PES Converter

Convert SVG vector files into Brother PES embroidery files. The project ships
a desktop GUI for interactive conversion and a command-line tool for scripting
and batch work. Everything runs on the Python standard library, so there is
nothing to install beyond Python itself.

## What it does

1. Parses an SVG and walks its element tree (`path`, `rect`, `circle`,
   `ellipse`, `line`, `polygon`, `polyline`), applying `transform` attributes
   (`translate`, `scale`, `rotate`, `matrix`, `skewX`, `skewY`).
2. Flattens curves and arcs into short line segments and subdivides long runs
   so no stitch exceeds the chosen stitch length.
3. Scales the design to a target hoop size in millimetres and maps each colour
   to the nearest Brother thread in the PES palette.
4. Writes a Brother PES v1 file (`#PES0001`), including the CEmbOne, CSewSeg,
   and PEC sections with thumbnails.

PES is a 2D stitch format. Coordinates are stored in raw units where 1 unit is
0.1 mm.

## Requirements

- Python 3.10+
- `tkinter` for the GUI (bundled with most Python installs; on Debian/Ubuntu,
  `sudo apt install python3-tk`)

No third-party packages are required. `Pillow`, `svg.path`, and `svgpathtools`
are auto-detected if present but are not needed.

## GUI

```bash
python3 main.py
```

Drop an SVG onto the window or click to browse. The preview shows the actual
flattened geometry that will be stitched. Adjust the settings, then click
**Convert to PES** and choose where to save the `.pes` file.

Settings:

| Setting | Default | Meaning |
| --- | --- | --- |
| Target Width | 130 mm | Hoop width to scale into |
| Target Height | 180 mm | Hoop height to scale into |
| Stitch Length | 2.0 mm | Maximum length of a single stitch |
| Flip Y axis | off | Mirror vertically (some machines expect this) |
| Scale to fit | on | Fit the design within the target size |
| Color reduction | off | Collapse similar colours |

The **Show PES Preview** toggle switches the canvas between the source SVG
geometry and the generated stitch path, so you can compare the two before
saving.

## Command line

```bash
# Convert to a PES-oriented stitch dump (JSON by default)
python3 svg_converter.py input.svg output.json

# Set hoop size and stitch length
python3 svg_converter.py input.svg --width 100 --height 100 --stitch-length 2.0

# CSV or the simple STAM text format
python3 svg_converter.py input.svg out.csv --format csv
python3 svg_converter.py input.svg --format stam
```

Options: `--width/-w`, `--height/-H`, `--stitch-length/-s`, `--flip-y`,
`--offset-x`, `--offset-y`, `--format/-f` (`json`, `csv`, `stam`). With no
output path the result prints to stdout.

To write a `.pes` binary directly, use the encoder from Python:

```python
from svg_converter import SVGConverter
from pes_encoder import PESEncoder

stitches = SVGConverter("input.svg").convert(
    target_width_mm=130, target_height_mm=180, stitch_length_mm=2.0,
)
with open("output.pes", "wb") as f:
    f.write(PESEncoder().encode(stitches))
```

## Project layout

- `main.py` — Tkinter GUI: file loading, live preview, settings, save.
- `svg_converter.py` — SVG parsing, path/transform math, stitch generation,
  and the CLI.
- `pes_encoder.py` — Brother PES v1 binary writer.
- `test_svg_converter.py` — unit tests for the converter.

## Tests

```bash
python3 -m pytest test_svg_converter.py -q
# or
python3 -m unittest test_svg_converter
```

## Known limitations

- Very compact arc syntax with packed flags (for example `a5 5 0 015 5`) is not
  fully disambiguated. Arcs are uncommon in logo and icon SVGs, but expand them
  to explicit numbers if a design relies on them.
- `<use>` references and embedded raster `<image>` elements are not stitched;
  only vector geometry is converted.
