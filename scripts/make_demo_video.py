"""Render the five-scene demonstration as a short silent MP4.

This reuses the frame renderer in make_demo_animation.py, so every waveform is
still drawn from a cocotb dump rather than an illustration. The MP4 exists
because the README GIF is capped at 660 x 360 and 21 seconds; the video renders
the same scenes at 1320 x 720, holds each finished waveform for a moment, and
adds a title and an end card. It is silent on purpose: there is no narration to
keep in sync, and every claim on screen is a number from the repository.

Produce the dumps first, exactly as make_demo_animation.py documents:

    cd test
    for t in test_uart_tx test_i2c_master test_ps2_device \
             test_usb_data_packet test_capture_roll; do
        make -B TESTCASE=$t && fst2vcd tb.fst > /tmp/$t.vcd
    done
    cd ..

then

    python3 scripts/make_demo_video.py

The output is docs/demo.mp4; intermediate frames stay in build/video.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/demo.mp4"
FRAMES = ROOT / "build/video"

# 1320 x 720 at 20 fps: 4 s of playhead plus a 2 s hold per scene, then cards.
SCENE_FRAMES = 80
SCENE_HOLD = 40
TITLE_FRAMES = 60
END_FRAMES = 100
FPS = 20

BG = "#0E1726"
INK = "#E8F0FA"
MID = "#93A7BF"
RULE = "#26374F"
BLUE = "#4FA3FF"
GREEN = "#6EE7A8"

FONT_BOLD = font_manager.findfont(
    font_manager.FontProperties(family="DejaVu Sans", weight="bold"))
FONT_MONO = font_manager.findfont(
    font_manager.FontProperties(family="DejaVu Sans Mono"))


def load_animation():
    path = ROOT / "scripts/make_demo_animation.py"
    spec = importlib.util.spec_from_file_location("demo_animation", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def card(lines, accent=BLUE):
    """A 1320 x 720 card with a left rule and up to three text sizes."""
    im = Image.new("RGB", (1320, 720), BG)
    d = ImageDraw.Draw(im)
    d.rectangle((72, 96, 78, 624), fill=accent)
    y = 120
    for text, size, colour, font in lines:
        f = ImageFont.truetype(font, size)
        d.text((112, y), text, font=f, fill=colour)
        y += int(size * 1.45)
    d.text((112, 636), "github.com/toshalkumbhar8979-design/Proteus",
           font=ImageFont.truetype(FONT_MONO, 20), fill=MID)
    return im


def main() -> int:
    anim = load_animation()
    anim.DPI = 200  # 6.6 x 3.6 in -> 1320 x 720, same layout, sharper text

    scenes = []
    for build in (anim.uart_scene, anim.i2c_scene, anim.ps2_scene,
                  anim.usb_scene, anim.capture_scene):
        try:
            scenes.append(build())
        except (SystemExit, FileNotFoundError) as exc:
            print(f"skip {build.__name__}: {exc}")
    if not scenes:
        print("no dumps found; see the docstring")
        return 1

    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True)

    index = 0

    def emit(im):
        nonlocal index
        im.save(FRAMES / f"f_{index:05d}.png")
        index += 1

    title = card([
        ("Proteus-1", 74, INK, FONT_BOLD),
        ("Field-reprogrammable protocol engine", 30, MID, FONT_MONO),
        ("Five protocols, one 8x4 IHP CMOS5L die", 26, INK, FONT_MONO),
        ("recorded from the cocotb suite, not drawn", 22, MID, FONT_MONO),
    ])
    for _ in range(TITLE_FRAMES):
        emit(title)

    for scene in scenes:
        for k in range(SCENE_FRAMES):
            emit(anim.frame(scene, k / (SCENE_FRAMES - 1)))
        last = Image.open(FRAMES / f"f_{index - 1:05d}.png")
        for _ in range(SCENE_HOLD):
            emit(last)
        print("scene:", scene.title)

    end = card([
        ("31/31 cocotb tests", 40, INK, FONT_BOLD),
        ("128 encodings in RTL/ISS lock-step · 6 formal invariants", 22, MID, FONT_MONO),
        ("542,450 um2 mapped · 32 MHz · 8x4 allocation", 26, GREEN, FONT_MONO),
        ("UART · SPI 0-3 · I2C · PS/2 · JTAG · USB · capture", 22, INK, FONT_MONO),
        ("MIT licensed; no silicon yet", 20, MID, FONT_MONO),
    ])
    for _ in range(END_FRAMES):
        emit(end)

    if "--frames-only" in sys.argv:
        print(f"rendered {index} frames in {FRAMES}; encode with ffmpeg")
        return 0

    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-framerate", str(FPS), "-i", str(FRAMES / "f_%05d.png"),
        "-c:v", "libx264", "-preset", "slow", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUT),
    ], check=True)
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KiB, {index} frames)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
