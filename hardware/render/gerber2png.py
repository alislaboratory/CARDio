#!/usr/bin/env python3
"""Rasterise EasyEDA Gerber/Excellon layers to greyscale PNG masks.

Pure-Python Gerber (RS-274X) -> SVG, then rsvg-convert -> PNG.
White = copper/opening/ink present, black = empty.
Every layer is drawn over the same board-sized frame so the masks line up.

Usage: gerber2png.py <gerber_dir> <out_dir> [px_per_mm]
"""
import math
import os
import re
import subprocess
import sys

ARC_STEP_DEG = 3.0


class Aperture:
    def __init__(self, kind, params, macro=None):
        self.kind = kind          # C, R, O, P or macro name
        self.params = params
        self.macro = macro        # list of primitive strings


def fmt(v):
    return ("%.4f" % v).rstrip("0").rstrip(".")


class GerberToSvg:
    def __init__(self, frame):
        self.frame = frame  # (x0, y0, x1, y1) in mm, gerber coords (y up)
        self.elems = []

    # gerber y-up -> svg y-down
    def p(self, x, y):
        return fmt(x), fmt(-y)

    def parse(self, text):
        int_d, dec_d = 4, 5
        m = re.search(r"%FSLAX(\d)(\d)Y\d\d\*%", text)
        if m:
            int_d, dec_d = int(m.group(1)), int(m.group(2))
        scale = 10 ** dec_d
        inch = "%MOIN*%" in text
        unit = 25.4 if inch else 1.0

        macros = {}
        for m in re.finditer(r"%AM([A-Za-z0-9_]+)\*(.*?)%", text, re.S):
            prims = [s.strip() for s in m.group(2).split("*") if s.strip()]
            macros[m.group(1)] = prims
        apertures = {}
        for m in re.finditer(r"%ADD(\d+)([A-Za-z0-9_]+),?([^*]*)\*%", text):
            code, kind, prm = int(m.group(1)), m.group(2), m.group(3)
            params = [float(v) * unit for v in prm.split("X")] if prm else []
            if kind in ("C", "R", "O", "P"):
                if kind == "P":
                    params = [float(v) for v in prm.split("X")]
                    params[0] *= unit
                apertures[code] = Aperture(kind, params)
            else:
                apertures[code] = Aperture(kind, params, macros.get(kind, []))

        # Strip extended commands, keep function-code statements.
        body = re.sub(r"%.*?%", "", text, flags=re.S)
        stmts = [s.strip() for s in body.replace("\n", "").replace("\r", "").split("*")]

        x = y = 0.0
        interp = 1
        ap = None
        region = False
        contour = []

        def coord(s, key, cur):
            mm = re.search(key + r"([+-]?\d+)", s)
            if not mm:
                return cur, False
            return int(mm.group(1)) / scale * unit, True

        for s in stmts:
            if not s or s.startswith("G04"):
                continue
            for g in re.findall(r"G(\d+)", s):
                g = int(g)
                if g in (1, 2, 3):
                    interp = g
                elif g == 36:
                    region, contour = True, []
                elif g == 37:
                    if len(contour) > 2:
                        self.polygon(contour)
                    region, contour = False, []
            dm = re.search(r"D(\d+)$", s)
            dcode = int(dm.group(1)) if dm else None
            if dcode is not None and dcode >= 10:
                ap = apertures.get(dcode)
                continue
            if not re.search(r"[XYIJ]", s):
                continue
            nx, _ = coord(s, "X", x)
            ny, _ = coord(s, "Y", y)
            i, _ = coord(s, "I", 0.0)
            j, _ = coord(s, "J", 0.0)
            if dcode is None:
                dcode = 1
            if dcode == 2:
                if region and len(contour) > 2:
                    self.polygon(contour)
                contour = [(nx, ny)] if region else []
            elif dcode == 1:
                pts = [(nx, ny)]
                if interp in (2, 3):
                    pts = self.arc_points(x, y, nx, ny, i, j, interp == 2)
                if region:
                    if not contour:
                        contour = [(x, y)]
                    contour.extend(pts)
                elif ap is not None:
                    self.stroke([(x, y)] + pts, ap)
            elif dcode == 3 and ap is not None:
                self.flash(nx, ny, ap)
            x, y = nx, ny

    @staticmethod
    def arc_points(x0, y0, x1, y1, i, j, cw):
        cx, cy = x0 + i, y0 + j
        r = math.hypot(x0 - cx, y0 - cy)
        a0 = math.atan2(y0 - cy, x0 - cx)
        a1 = math.atan2(y1 - cy, x1 - cx)
        if cw:
            sweep = a0 - a1
            if sweep <= 1e-9:
                sweep += 2 * math.pi
            sweep = -sweep
        else:
            sweep = a1 - a0
            if sweep <= 1e-9:
                sweep += 2 * math.pi
        n = max(2, int(abs(math.degrees(sweep)) / ARC_STEP_DEG))
        return [(cx + r * math.cos(a0 + sweep * k / n), cy + r * math.sin(a0 + sweep * k / n))
                for k in range(1, n + 1)]

    def polygon(self, pts, extra=""):
        d = "M" + " L".join("%s %s" % self.p(px, py) for px, py in pts) + "Z"
        self.elems.append('<path d="%s"%s/>' % (d, extra))

    def stroke(self, pts, ap):
        if ap.kind == "C":
            w = ap.params[0]
            cap = "round"
        elif ap.kind in ("R", "O"):
            w = min(ap.params[0], ap.params[1])
            cap = "round" if ap.kind == "O" else "square"
        else:
            w, cap = 0.1, "round"
        if w <= 0.02:  # EasyEDA's hairline "no-aperture" draws
            return
        d = "M" + " L".join("%s %s" % self.p(px, py) for px, py in pts)
        self.elems.append('<path d="%s" fill="none" stroke="#fff" stroke-width="%s" '
                          'stroke-linecap="%s" stroke-linejoin="round"/>' % (d, fmt(w), cap))

    def flash(self, x, y, ap):
        k, pr = ap.kind, ap.params
        if k == "C":
            self.circle(x, y, pr[0] / 2)
        elif k == "R":
            w, h = pr[0], pr[1]
            self.polygon([(x - w / 2, y - h / 2), (x + w / 2, y - h / 2),
                          (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)])
        elif k == "O":
            w, h = pr[0], pr[1]
            r = min(w, h) / 2
            if w >= h:
                pts = [(x - w / 2 + r, y)] + [(x + w / 2 - r, y)]
            else:
                pts = [(x, y - h / 2 + r), (x, y + h / 2 - r)]
            d = "M%s %sL%s %s" % (self.p(*pts[0]) + self.p(*pts[1]))
            self.elems.append('<path d="%s" fill="none" stroke="#fff" stroke-width="%s" '
                              'stroke-linecap="round"/>' % (d, fmt(2 * r)))
        elif k == "P":
            dia, n = pr[0], int(pr[1])
            rot = math.radians(pr[2]) if len(pr) > 2 else 0
            self.polygon([(x + dia / 2 * math.cos(rot + 2 * math.pi * q / n),
                           y + dia / 2 * math.sin(rot + 2 * math.pi * q / n)) for q in range(n)])
        else:
            self.flash_macro(x, y, ap)

    def circle(self, x, y, r):
        cx, cy = self.p(x, y)
        self.elems.append('<circle cx="%s" cy="%s" r="%s"/>' % (cx, cy, fmt(r)))

    def flash_macro(self, x, y, ap):
        vars_ = {"$%d" % (n + 1): v for n, v in enumerate(ap.params)}

        def val(tok):
            tok = tok.strip()
            for name, v in sorted(vars_.items(), key=lambda kv: -len(kv[0])):
                tok = tok.replace(name, repr(v))
            tok = tok.replace("x", "*").replace("X", "*")
            return float(eval(tok, {"__builtins__": {}}))  # noqa: S307 (macro arithmetic only)

        for prim in ap.macro:
            if prim.startswith("0"):
                continue
            f = [val(t) for t in prim.split(",")]
            code = int(f[0])

            def rot(px, py, deg):
                a = math.radians(deg)
                return (px * math.cos(a) - py * math.sin(a), px * math.sin(a) + py * math.cos(a))

            if code == 1:      # circle: exp, dia, cx, cy[, rot]
                cx, cy = rot(f[3], f[4], f[5] if len(f) > 5 else 0)
                self.circle(x + cx, y + cy, f[2] / 2)
            elif code == 4:    # outline: exp, n, x0, y0, ... , rot
                n = int(f[2])
                pts = [(f[3 + 2 * q], f[4 + 2 * q]) for q in range(n + 1)]
                r = f[3 + 2 * (n + 1)] if len(f) > 3 + 2 * (n + 1) else 0
                self.polygon([(x + a, y + b) for a, b in (rot(px, py, r) for px, py in pts)])
            elif code == 21:   # centre line: exp, w, h, cx, cy, rot
                w, h, cx, cy, r = f[2], f[3], f[4], f[5], f[6]
                pts = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2),
                       (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]
                self.polygon([(x + a, y + b) for a, b in (rot(px, py, r) for px, py in pts)])
            elif code == 20:   # vector line: exp, w, x0, y0, x1, y1, rot
                w, x0, y0, x1, y1, r = f[2:8]
                dx, dy = x1 - x0, y1 - y0
                ln = math.hypot(dx, dy) or 1
                nx, ny = -dy / ln * w / 2, dx / ln * w / 2
                pts = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
                self.polygon([(x + a, y + b) for a, b in (rot(px, py, r) for px, py in pts)])

    def parse_drill(self, text):
        tools = {}
        for m in re.finditer(r"^T(\d+)C([\d.]+)", text, re.M):
            tools[int(m.group(1))] = float(m.group(2))
        dia = 0.3
        body = text.split("%", 1)[1] if "%" in text else text

        def num(s):
            return int(s) / 1000.0

        for line in body.splitlines():
            line = line.strip()
            m = re.match(r"^T(\d+)$", line)
            if m:
                dia = tools.get(int(m.group(1)), dia)
                continue
            m = re.match(r"^X(\d+)Y(\d+)G85X(\d+)Y(\d+)", line)
            if m:
                x0, y0, x1, y1 = (num(v) for v in m.groups())
                d = "M%s %sL%s %s" % (self.p(x0, y0) + self.p(x1, y1))
                self.elems.append('<path d="%s" fill="none" stroke="#fff" stroke-width="%s" '
                                  'stroke-linecap="round"/>' % (d, fmt(dia)))
                continue
            m = re.match(r"^X(\d+)Y(\d+)$", line)
            if m:
                self.circle(num(m.group(1)), num(m.group(2)), dia / 2)

    def svg(self, px_per_mm):
        x0, y0, x1, y1 = self.frame
        w, h = x1 - x0, y1 - y0
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                'viewBox="%s %s %s %s">\n<rect x="%s" y="%s" width="%s" height="%s" fill="#000"/>\n'
                '<g fill="#fff">\n%s\n</g>\n</svg>\n') % (
            round(w * px_per_mm), round(h * px_per_mm), fmt(x0), fmt(-y1), fmt(w), fmt(h),
            fmt(x0), fmt(-y1), fmt(w), fmt(h), "\n".join(self.elems))


def outline_frame(path):
    """Board outline bounds from the outline layer's centre line."""
    xs, ys = [], []
    text = open(path).read()
    for m in re.finditer(r"X(\d+)Y(\d+)D0", text):
        xs.append(int(m.group(1)) / 1e5)
        ys.append(int(m.group(2)) / 1e5)
    return min(xs), min(ys), max(xs), max(ys)


LAYERS = {
    "top_copper": ["Gerber_TopLayer.GTL"],
    "top_mask": ["Gerber_TopSolderMaskLayer.GTS"],
    "top_silk": ["Gerber_TopSilkscreenLayer.GTO"],
    "bottom_copper": ["Gerber_BottomLayer.GBL"],
    "bottom_mask": ["Gerber_BottomSolderMaskLayer.GBS"],
    "bottom_silk": ["Gerber_BottomSilkscreenLayer.GBO"],
    "inner": ["Gerber_InnerLayer1.G1", "Gerber_InnerLayer2.G2"],
    "drills": ["Drill_PTH_Through.DRL", "Drill_PTH_Through_Via.DRL", "Drill_NPTH_Through.DRL"],
}


def rasterise(src, out, ppm=80.0):
    """Write <layer>.png masks for every entry in LAYERS into out/. Returns the board frame."""
    os.makedirs(out, exist_ok=True)
    frame = outline_frame(os.path.join(src, "Gerber_BoardOutlineLayer.GKO"))
    for name, files in LAYERS.items():
        g = GerberToSvg(frame)
        for f in files:
            text = open(os.path.join(src, f)).read()
            if f.upper().endswith(".DRL"):
                g.parse_drill(text)
            else:
                g.parse(text)
        svg_path = os.path.join(out, name + ".svg")
        with open(svg_path, "w") as fh:
            fh.write(g.svg(ppm))
        subprocess.run(["rsvg-convert", "-b", "black", "-o", os.path.join(out, name + ".png"), svg_path],
                       check=True)
    return frame


def main():
    src, out = sys.argv[1], sys.argv[2]
    ppm = float(sys.argv[3]) if len(sys.argv) > 3 else 80.0
    frame = rasterise(src, out, ppm)
    print("board frame", frame, "size %.3f x %.3f mm" % (frame[2] - frame[0], frame[3] - frame[1]))


if __name__ == "__main__":
    main()
