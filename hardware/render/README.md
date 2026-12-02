# Renders

Blender scripts that make the renders in [`docs/images/renders/`](../../docs/images/renders/) straight from the fabrication files, so they can be regenerated whenever the board changes.

<p align="center">
  <img src="../../docs/images/renders/hero.jpg" alt="CARDio rendered in Blender">
</p>

## Running

You need Blender 5 (these were made with 5.3) and `rsvg-convert` from librsvg (`brew install librsvg` on macOS). From the repository root:

```bash
blender --background --factory-startup --python hardware/render/render.py
```

On macOS, `blender` is `/Applications/Blender.app/Contents/MacOS/Blender`. That renders every shot at full quality into `docs/images/renders/`. It uses the GPU through Metal and takes 2 to 3 minutes per shot (about 12 minutes for all five) on an Apple M5 Pro. For quick, low-resolution versions add `--preview` (written as `<shot>_preview.jpg`, which git ignores), and name shots to render only those:

```bash
blender --background --factory-startup --python hardware/render/render.py -- --preview hero macro
```

| Shot | |
| --- | --- |
| `hero` | Three-quarter view on a dark surface, a heartbeat travelling up the tree |
| `top` | Straight down on the front |
| `back` | Straight down on the back |
| `macro` | Low close-up along the LEDs of the spinal cord |
| `angle_back` | The back, tilted up off the surface |
| `thumb` | A thumb on the sensor while plugged in: a heartbeat on the tree and the sensor's red LED glowing through the fingertip |
| `pile` | Five cards stacked one at a time with rigid-body physics, the top one plugged in with a slow blue heartbeat |
| `wallet` | Pulled half out of a cognac leather bifold. Unplugged, so the LEDs are dark |

## How it works

- [`gerber2png.py`](gerber2png.py) rasterises each layer (copper, solder mask, silkscreen, drills) to a greyscale mask at 80 px/mm, all on the same board-sized frame. It's a small pure-Python reader for EasyEDA's RS-274X Gerbers and Excellon drill files that writes SVG for `rsvg-convert` to turn into PNG. It also works on its own: `python3 gerber2png.py <gerber dir> <out dir> [px/mm]`.
- [`build_scene.py`](build_scene.py) builds the card: the board outline extruded to 1.6 mm, with top and bottom materials that combine those masks into black solder mask, HASL pads, white silkscreen (clipped at mask openings) and drilled holes, plus relief from the copper and ink. The components are procedural models sized to their packages (chip passives, SOT-223, SOT-23-6, QFN-32, the MAX30102, the crystal, the WS2812B-2020s and the USB-C receptacle), placed and rotated from [`CARDio_Rev3.0_CPL.csv`](../fabrication/CARDio_Rev3.0_CPL.csv).
- [`props.py`](props.py) models everything that isn't the card:
  - a thumb, lofted from cross-sections along its length, with subsurface-scattering skin, a nail, and flesh that bulges down around the sensor;
  - a USB-C plug and cable for the shots where the card is lit (it has no battery);
  - plain cards and the leather wallet (layered pockets, edge paint, saddle stitching);
  - the pile, where each card is lowered onto the ones already placed and settles under Blender's rigid-body physics, using a box-per-part collision proxy so the components rest on each other.
- [`shots.py`](shots.py) sets up the studio (three area lights, a dark floor, and Blender's bundled studio HDRI for reflections), the cameras, and the LEDs. The LED colours come from [`firmware/src/color.h`](../../firmware/src/color.h). Each lit LED also gets a small point light, light-linked so that it lights the board around the LED but not the LED itself.

The scene is in millimetres (1 Blender unit = 1 mm). Blender treats light power and lens apertures as if units were metres, so `shots.py` scales light power by 10⁶ and divides f-stops by 1000. The f-stops in the shot definitions are therefore real-world values.
