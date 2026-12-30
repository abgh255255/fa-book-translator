#!/usr/bin/env python3
"""Render translated Persian RTL diagrams to editable SVG and high-DPI PNG.

Supports:
  1. Simple node-and-edge JSON spec (templates/figure-spec.schema.json)
  2. Custom HTML+SVG files (--html path.html) for complex layouts/flow arrows

Rendering backend selection (cross-platform):
  - For HTML+SVG input or when Pillow lacks libraqm (common on Windows):
    automatically uses headless Chrome or Microsoft Edge for exact HarfBuzz RTL shaping!
  - For simple JSON specs on environments with Pillow + libraqm (e.g. Linux):
    renders PNG directly via Pillow with auto-detected Persian fonts.
"""
from __future__ import annotations
import argparse, html, json, math, os, shutil, subprocess, tempfile
from pathlib import Path

def find_arabic_font() -> tuple[str | None, str]:
    """Return (font_path, css_family_name) across Windows, macOS, and Linux."""
    candidates: list[tuple[str, str]] = []
    if os.name == "nt":
        local_fonts = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"
        sys_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for base in (local_fonts, sys_fonts):
            candidates.extend([
                (str(base / "Vazirmatn-Regular.ttf"), "Vazirmatn"),
                (str(base / "Vazir.ttf"), "Vazir"),
                (str(base / "NotoNaskhArabic-Regular.ttf"), "Noto Naskh Arabic"),
                (str(base / "NotoSansArabic-Regular.ttf"), "Noto Sans Arabic"),
                (str(base / "tahoma.ttf"), "Tahoma"),
                (str(base / "arial.ttf"), "Arial"),
            ])
    else:
        candidates.extend([
            ("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf", "Noto Naskh Arabic"),
            ("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf", "Noto Sans Arabic"),
            ("/usr/share/fonts/truetype/vazir/Vazir.ttf", "Vazir"),
            ("/Library/Fonts/Vazir.ttf", "Vazir"),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVu Sans"),
        ])
    for fp, fam in candidates:
        if Path(fp).exists():
            return fp, fam
    return None, "Vazirmatn, Vazir, Noto Naskh Arabic, Tahoma, sans-serif"

def find_browser() -> str | None:
    """Locate Chrome or Microsoft Edge for headless HTML+SVG RTL rendering."""
    for cmd in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        p = shutil.which(cmd)
        if p:
            return p
    win_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for wp in win_paths:
        if Path(wp).exists():
            return wp
    return None

def render_with_browser(html_path: Path, png_path: Path, width: int, height: int, scale: int = 2, crop_pad: int = 24) -> bool:
    browser = find_browser()
    if not browser:
        return False
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        raw_png = Path(tf.name)
    try:
        cmd = [
            browser,
            "--headless",
            "--disable-gpu",
            f"--force-device-scale-factor={scale}",
            f"--window-size={width},{height}",
            f"--screenshot={raw_png}",
            html_path.resolve().as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not raw_png.exists() or raw_png.stat().st_size == 0:
            return False
        try:
            from PIL import Image, ImageChops
            im = Image.open(raw_png).convert("RGB")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bb = ImageChops.difference(im, bg).getbbox()
            if bb:
                bb = (max(0, bb[0] - crop_pad), max(0, bb[1] - crop_pad),
                      min(im.width, bb[2] + crop_pad), min(im.height, bb[3] + crop_pad))
                im = im.crop(bb)
            im.save(png_path, dpi=(300, 300))
        except ImportError:
            shutil.copy2(raw_png, png_path)
        return True
    finally:
        raw_png.unlink(missing_ok=True)

def build_svg_from_spec(spec: dict, font_family: str) -> str:
    width = int(spec["width"])
    height = int(spec["height"])
    nodes = {n["id"]: n for n in spec.get("nodes", [])}
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" direction="rtl">',
        '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#526779"/></marker></defs>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for e in spec.get("edges", []):
        if e["from"] not in nodes or e["to"] not in nodes:
            raise ValueError(f"Unknown edge endpoint: {e}")
        a, b = nodes[e["from"]], nodes[e["to"]]
        acx, acy = float(a["x"]) + float(a.get("width", 180)) / 2, float(a["y"]) + float(a.get("height", 72)) / 2
        bcx, bcy = float(b["x"]) + float(b.get("width", 180)) / 2, float(b["y"]) + float(b.get("height", 72)) / 2
        dx, dy = bcx - acx, bcy - acy
        dist = max(math.hypot(dx, dy), 1.0)
        ux, uy = dx / dist, dy / dist
        ta = min((float(a.get("width", 180)) / 2) / max(abs(ux), 1e-9), (float(a.get("height", 72)) / 2) / max(abs(uy), 1e-9))
        tb = min((float(b.get("width", 180)) / 2) / max(abs(ux), 1e-9), (float(b.get("height", 72)) / 2) / max(abs(uy), 1e-9))
        ax, ay, bx, by = acx + ux * ta, acy + uy * ta, bcx - ux * tb, bcy - uy * tb
        dash = ' stroke-dasharray="8 6"' if e.get("style") == "dashed" else ""
        parts.append(f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" stroke="#526779" stroke-width="2.5" marker-end="url(#arrow)"{dash}/>')
        if e.get("label"):
            mx, my = (ax + bx) / 2, (ay + by) / 2 - 8
            parts.append(f'<text x="{mx}" y="{my}" text-anchor="middle" font-family="{font_family}, sans-serif" font-size="16" fill="#243746" direction="rtl">{html.escape(str(e["label"]))}</text>')
    for n in spec.get("nodes", []):
        x, y = float(n["x"]), float(n["y"])
        w, h = float(n.get("width", 180)), float(n.get("height", 72))
        shape = n.get("shape", "round")
        fill = n.get("fill", "#F4F7FA")
        stroke = n.get("stroke", "#29465B")
        if shape == "ellipse":
            geom = f'<ellipse cx="{x+w/2}" cy="{y+h/2}" rx="{w/2}" ry="{h/2}"'
        elif shape == "diamond":
            geom = f'<polygon points="{x+w/2},{y} {x+w},{y+h/2} {x+w/2},{y+h} {x},{y+h/2}"'
        elif shape == "rect":
            geom = f'<rect x="{x}" y="{y}" width="{w}" height="{h}"'
        elif shape == "arrow_left":
            head = min(w * 0.28, 48)
            geom = f'<polygon points="{x+w},{y+h*0.18} {x+head},{y+h*0.18} {x+head},{y} {x},{y+h/2} {x+head},{y+h} {x+head},{y+h*0.82} {x+w},{y+h*0.82}"'
        elif shape == "arrow_right":
            head = min(w * 0.28, 48)
            geom = f'<polygon points="{x},{y+h*0.18} {x+w-head},{y+h*0.18} {x+w-head},{y} {x+w},{y+h/2} {x+w-head},{y+h} {x+w-head},{y+h*0.82} {x},{y+h*0.82}"'
        else:
            geom = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14"'
        parts.append(f'{geom} fill="{fill}" stroke="{stroke}" stroke-width="2.2"/>')
        lines = str(n["label"]).split("\n")
        line_h = 24
        start = y + h / 2 - (len(lines) - 1) * line_h / 2 + 6
        for i, line in enumerate(lines):
            parts.append(f'<text x="{x+w/2}" y="{start+i*line_h}" text-anchor="middle" font-family="{font_family}, sans-serif" font-size="{n.get("font_size", 17)}" fill="#1e293b" direction="rtl">{html.escape(line)}</text>')
    if spec.get("title"):
        parts.append(f'<text x="{width/2}" y="34" text-anchor="middle" font-family="{font_family}, sans-serif" font-size="22" font-weight="bold" fill="#000000" direction="rtl">{html.escape(str(spec["title"]))}</text>')
    if spec.get("source_credit"):
        parts.append(f'<text x="{width-16}" y="{height-14}" text-anchor="end" font-family="{font_family}, sans-serif" font-size="12" fill="#526779" direction="rtl">{html.escape(str(spec["source_credit"]))}</text>')
    parts.append("</svg>")
    return "".join(parts)

def render_spec(spec: dict, out: Path, scale: int = 2) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    font_path, font_family = find_arabic_font()
    svg_str = build_svg_from_spec(spec, font_family)
    svg_path = out.with_suffix(".svg")
    svg_path.write_text(svg_str, encoding="utf-8")
    png_path = out.with_suffix(".png")
    width, height = int(spec["width"]), int(spec["height"])

    # Prefer browser HarfBuzz shaping when available (works identically on Windows/macOS/Linux)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
        tf.write(f'<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8"/><style>html,body{{margin:0;padding:0;background:#fff;overflow:hidden;}}</style></head><body>{svg_str}</body></html>')
        html_tmp = Path(tf.name)
    try:
        if render_with_browser(html_tmp, png_path, width, height, scale=scale):
            print(f"Created {svg_path} and {png_path} (browser RTL backend)")
            return
    finally:
        html_tmp.unlink(missing_ok=True)

    # Fallback: Pillow + libraqm
    try:
        from PIL import Image, ImageDraw, ImageFont, features
        if not features.check("raqm"):
            print(f"Created {svg_path}. WARNING: Neither Chrome/Edge nor Pillow+libraqm is available; PNG skipped to avoid broken Persian shaping.")
            return
        if not font_path:
            raise RuntimeError("No Arabic-capable font found. Install Vazirmatn/Vazir/Noto Naskh Arabic.")
        im = Image.new("RGB", (width * scale, height * scale), "white")
        draw = ImageDraw.Draw(im)
        def fnt(sz): return ImageFont.truetype(font_path, int(sz * scale))
        def ctext(text, cx, cy, fo, fill="#1e293b"):
            draw.text((int(cx * scale), int(cy * scale)), text, font=fo, fill=fill, anchor="mm", direction="rtl", language="fa", align="center")
        nodes = {n["id"]: n for n in spec.get("nodes", [])}
        for e in spec.get("edges", []):
            a, b = nodes[e["from"]], nodes[e["to"]]
            acx, acy = float(a["x"]) + float(a.get("width", 180)) / 2, float(a["y"]) + float(a.get("height", 72)) / 2
            bcx, bcy = float(b["x"]) + float(b.get("width", 180)) / 2, float(b["y"]) + float(b.get("height", 72)) / 2
            dx, dy = bcx - acx, bcy - acy
            dist = max(math.hypot(dx, dy), 1.0)
            ux, uy = dx / dist, dy / dist
            ta = min((float(a.get("width", 180)) / 2) / max(abs(ux), 1e-9), (float(a.get("height", 72)) / 2) / max(abs(uy), 1e-9))
            tb = min((float(b.get("width", 180)) / 2) / max(abs(ux), 1e-9), (float(b.get("height", 72)) / 2) / max(abs(uy), 1e-9))
            ax, ay, bx, by = (acx + ux * ta) * scale, (acy + uy * ta) * scale, (bcx - ux * tb) * scale, (bcy - uy * tb) * scale
            draw.line((ax, ay, bx, by), fill="#526779", width=5)
            ang = math.atan2(by - ay, bx - ax)
            L, W = 18 * scale, 10 * scale
            draw.polygon([(bx, by), (bx - L * math.cos(ang) + W * math.sin(ang), by - L * math.sin(ang) - W * math.cos(ang)),
                          (bx - L * math.cos(ang) - W * math.sin(ang), by - L * math.sin(ang) + W * math.cos(ang))], fill="#526779")
            if e.get("label"):
                ctext(str(e["label"]), (ax + bx) / (2 * scale), (ay + by) / (2 * scale) - 14, fnt(16), "#243746")
        for n in spec.get("nodes", []):
            x, y = float(n["x"]) * scale, float(n["y"]) * scale
            w, h = float(n.get("width", 180)) * scale, float(n.get("height", 72)) * scale
            fill, stroke, shape = n.get("fill", "#F4F7FA"), n.get("stroke", "#29465B"), n.get("shape", "round")
            if shape == "ellipse": draw.ellipse((x, y, x + w, y + h), fill=fill, outline=stroke, width=5)
            elif shape == "diamond": draw.polygon([(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)], fill=fill, outline=stroke)
            elif shape == "rect": draw.rectangle((x, y, x + w, y + h), fill=fill, outline=stroke, width=5)
            else: draw.rounded_rectangle((x, y, x + w, y + h), radius=24 * scale, fill=fill, outline=stroke, width=5)
            lines = str(n["label"]).split("\n")
            fo = fnt(n.get("font_size", 17))
            lh = 27 * scale
            for i, line in enumerate(lines):
                ctext(line, (x + w / 2) / scale, (y + h / 2 + (i - (len(lines) - 1) / 2) * lh) / scale, fo)
        if spec.get("title"): ctext(str(spec["title"]), width / 2, 34, fnt(22))
        if spec.get("source_credit"): draw.text((width * scale - 16 * scale, height * scale - 14 * scale), str(spec["source_credit"]), font=fnt(12), fill="#526779", anchor="rs", direction="rtl", language="fa")
        im.save(png_path, dpi=(300, 300))
        print(f"Created {svg_path} and {png_path} (Pillow+libraqm backend)")
    except ImportError:
        print(f"Created {svg_path}. Install Pillow or Chrome/Edge to also generate PNG.")

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("spec", nargs="?", help="JSON figure spec file")
    ap.add_argument("--html", help="Custom HTML+SVG file to render directly with headless Chrome/Edge")
    ap.add_argument("--width", type=int, default=1280, help="Viewport width for --html mode")
    ap.add_argument("--height", type=int, default=600, help="Viewport height for --html mode")
    ap.add_argument("--scale", type=int, default=2, help="Device scale factor (2 or 3 for crisp 300-DPI Word diagrams)")
    ap.add_argument("--out", required=True, help="Output base path (without extension or .png/.svg)")
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.html:
        png = out.with_suffix(".png")
        if not render_with_browser(Path(args.html), png, args.width, args.height, scale=args.scale):
            raise RuntimeError("Headless Chrome/Edge not found for --html rendering.")
        print(f"Rendered {png} from {args.html}")
    elif args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
        render_spec(spec, out, scale=args.scale)
    else:
        ap.print_help()
        raise SystemExit(2)

if __name__ == "__main__":
    main()
