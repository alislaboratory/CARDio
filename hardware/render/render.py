"""Render CARDio in Blender from the fabrication files.

    blender --background --factory-startup --python hardware/render/render.py -- [--preview] [shot ...]

Shots: hero, top, back, macro, angle_back, thumb, pile, wallet (default: all). Images are written to
docs/images/renders/<shot>.jpg; --preview writes small, fast <shot>_preview.jpg
files instead. Needs rsvg-convert (librsvg) on the PATH to rasterise the Gerbers.
"""
import os
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

import build_scene  # noqa: E402
import gerber2png  # noqa: E402
import shots  # noqa: E402

GERBERS = os.path.join(REPO, "hardware", "fabrication", "CARDio_Rev3.0_gerbers.zip")
CPL = os.path.join(REPO, "hardware", "fabrication", "CARDio_Rev3.0_CPL.csv")
OUT_DIR = os.path.join(REPO, "docs", "images", "renders")


def main(argv):
    preview = "--preview" in argv
    names = [a for a in argv if not a.startswith("--")] or list(shots.SHOTS)
    unknown = [n for n in names if n not in shots.SHOTS]
    if unknown:
        sys.exit("unknown shot(s): %s (choose from %s)" % (", ".join(unknown), ", ".join(shots.SHOTS)))
    os.makedirs(OUT_DIR, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cardio-render-") as tmp:
        gerber_dir = os.path.join(tmp, "gerbers")
        tex_dir = os.path.join(tmp, "tex")
        with zipfile.ZipFile(GERBERS) as z:
            z.extractall(gerber_dir)
        gerber2png.rasterise(gerber_dir, tex_dir, ppm=80.0)
        build_scene.build(tex_dir, CPL)
        for name in names:
            t = time.time()
            out = os.path.join(OUT_DIR, name + ("_preview.jpg" if preview else ".jpg"))
            shots.render(name, out, "preview" if preview else "final")
            print("rendered %s in %.0f s -> %s" % (name, time.time() - t, out), flush=True)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
