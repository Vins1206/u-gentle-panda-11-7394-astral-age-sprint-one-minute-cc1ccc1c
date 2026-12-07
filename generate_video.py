#!/usr/bin/env python3
"""ASTRAL AGE — pilot generator.

Renders eight original 80s New Age space-magic-fantasy shots (1080x1920),
synthesises an original ambient synth-pad soundtrack, and assembles them
into a 60-second vertical MP4 (video.mp4) with slow zooms and crossfades.

Everything is generated here from scratch: no borrowed images, clips,
music, logos or characters. The hooded traveller is an original character
drawn procedurally; the same figure opens shot 1 and returns in shot 8.

Run:  python3 generate_video.py
Writes video.mp4 next to this file and prints its path.
Requires: numpy, Pillow, ffmpeg/ffprobe on PATH.
"""

import math
import os
import random
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1080, 1920
DURATION = 60.0
N_SHOTS = 8
FPS = 30

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def font(size, bold=True):
    try:
        return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)
    except Exception:
        return ImageFont.load_default()


# ---------------------------------------------------------------- helpers

def sky(stops):
    """Vertical gradient. stops: list of (pos 0..1, (r,g,b))."""
    ys = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    arr = np.zeros((H, W, 3), dtype=np.float32)
    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        m = (ys >= p0) & (ys <= p1)
        t = np.clip((ys - p0) / max(p1 - p0, 1e-6), 0, 1)
        for ch in range(3):
            arr[:, :, ch] += np.where(
                m[:, :, 0], c0[ch] + (c1[ch] - c0[ch]) * t[:, :, 0], 0)
    return arr


def add_glow(arr, cx, cy, r, color, strength=1.0):
    """Soft radial glow added to the float image."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(r, 1)
    fall = np.clip(1 - d, 0, 1) ** 2.5
    for ch in range(3):
        arr[:, :, ch] += fall * color[ch] * strength
    return arr


def add_stars(arr, seed, count=420, ymax=1.0):
    rng = random.Random(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(count):
        x = rng.uniform(0, W)
        y = rng.uniform(0, H * ymax)
        r = rng.choice([1, 1, 1, 2, 2, 3])
        b = rng.randint(140, 255)
        tint = rng.choice([(255, 255, 255), (200, 220, 255),
                           (255, 220, 240), (255, 240, 200)])
        d.ellipse([x - r, y - r, x + r, y + r],
                  fill=tint + (b,))
        if r >= 3 and rng.random() < 0.5:  # sparkle cross
            d.line([x - 9, y, x + 9, y], fill=tint + (150,), width=1)
            d.line([x, y - 9, x, y + 9], fill=tint + (150,), width=1)
    base = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
    base.paste(layer, (0, 0), layer)
    return np.asarray(base).astype(np.float32)


def finish(arr):
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def glow_shape(size, draw_fn, blur=28):
    """Draw bright shapes on a layer, blur, return RGBA layer for screening."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    draw_fn(d)
    return layer.filter(ImageFilter.GaussianBlur(blur))


def screen(base_img, layer):
    """Additive screen of a blurred glow layer onto base image."""
    base = np.asarray(base_img).astype(np.float32)
    gl = np.asarray(layer).astype(np.float32)
    a = (gl[:, :, 3:4] / 255.0)
    out = 255 - (255 - base) * (1 - a * gl[:, :, :3] / 255.0)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")


def chrome_polygon(d, pts, top=(240, 245, 255), mid=(160, 175, 205),
                   bot=(40, 48, 80)):
    """Fill a polygon with a vertical chrome gradient + bright edge."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = int(min(xs)), int(max(xs)), int(min(ys)), int(max(ys))
    grad = Image.new("RGB", (x1 - x0, y1 - y0))
    gd = ImageDraw.Draw(grad)
    for y in range(y1 - y0):
        t = y / max(y1 - y0 - 1, 1)
        if t < 0.45:
            c = tuple(int(top[i] + (mid[i] - top[i]) * (t / 0.45))
                      for i in range(3))
        else:
            c = tuple(int(mid[i] + (bot[i] - mid[i]) * ((t - 0.45) / 0.55))
                      for i in range(3))
        # chrome banding
        band = 1.0 + 0.18 * math.sin(t * math.pi * 7)
        c = tuple(max(0, min(255, int(v * band))) for v in c)
        gd.line([(0, y), (x1 - x0, y)], fill=c)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    tmp = Image.new("RGB", (W, H), (0, 0, 0))
    tmp.paste(grad, (x0, y0))
    return tmp, mask


def draw_traveller(d, x, y, s, rim=(120, 220, 255), cloak=(12, 10, 26)):
    """Original hooded traveller, standing, staff in right hand.

    (x, y) = ground point under the feet; s = height in px.
    Drawn as a dark silhouette with a coloured rim light and a glowing
    chest sigil so the figure reads at any scale.
    """
    w = s * 0.30
    # rim-light copy, offset up-left
    rx, ry = x - s * 0.012, y - s * 0.012
    d.polygon([(rx - w, y), (rx - w * 0.62, y - s * 0.62),
               (rx - w * 0.30, y - s * 0.86), (rx + w * 0.30, y - s * 0.86),
               (rx + w * 0.62, y - s * 0.62), (rx + w, y)], fill=rim)
    # cloak
    d.polygon([(x - w, y), (x - w * 0.62, y - s * 0.62),
               (x - w * 0.30, y - s * 0.86), (x + w * 0.30, y - s * 0.86),
               (x + w * 0.62, y - s * 0.62), (x + w, y)], fill=cloak)
    # hood
    hr = s * 0.115
    hx, hy = x, y - s * 0.90
    d.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill=cloak)
    d.polygon([(hx - hr * 0.9, hy - hr * 0.2), (hx, hy - hr * 1.75),
               (hx + hr * 0.9, hy - hr * 0.2)], fill=cloak)
    # face shadow with two faint star eyes
    d.ellipse([hx - hr * 0.55, hy - hr * 0.45, hx + hr * 0.55, hy + hr * 0.35],
              fill=(4, 3, 10))
    for ex in (-hr * 0.22, hr * 0.22):
        d.ellipse([hx + ex - 2, hy - 3, hx + ex + 2, hy + 1],
                  fill=(190, 235, 255))
    # staff + orb
    sx = x + w * 0.78
    d.line([sx, y - s * 1.02, sx, y], fill=(30, 26, 48), width=max(3, int(s * 0.012)))
    d.ellipse([sx - s * 0.035, y - s * 1.10, sx + s * 0.035, y - s * 1.03],
              fill=(200, 240, 255))
    # chest sigil: tiny eight-point star
    cx, cy, r = x, y - s * 0.68, s * 0.045
    pts = []
    for i in range(16):
        ang = math.pi * i / 8
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    d.polygon(pts, fill=(255, 220, 130))


def traveller_glow(img, x, y, s):
    """Glow halo around staff orb + chest sigil, screened on."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    sx = x + s * 0.30 * 0.78
    d.ellipse([sx - 60, y - s * 1.10 - 60, sx + 60, y - s * 1.10 + 60],
              fill=(140, 210, 255, 170))
    d.ellipse([x - 40, y - s * 0.68 - 40, x + 40, y - s * 0.68 + 40],
              fill=(255, 210, 120, 140))
    return screen(img, layer.filter(ImageFilter.GaussianBlur(34)))


def title_text(img, text, y, size=110, color=(255, 240, 250),
               sub=None, sub_size=44):
    d = ImageDraw.Draw(img, "RGBA")
    f = font(size)
    tw = d.textlength(text, font=f)
    # letterspaced by drawing per character
    x = (W - tw) / 2
    d.rectangle([x - 30, y - 18, x + tw + 30, y + size + 26],
                fill=(10, 6, 30, 110))
    d.text((x, y), text, font=f, fill=color + (255,))
    d.line([x, y + size + 14, x + tw, y + size + 14],
           fill=(255, 190, 120, 255), width=3)
    if sub:
        sf = font(sub_size, bold=False)
        sw = d.textlength(sub, font=sf)
        d.text(((W - sw) / 2, y + size + 34), sub, font=sf,
               fill=(210, 225, 255, 255))
    return img


def sigil(d, cx, cy, r, color=(255, 210, 120), width=5):
    """Glowing mandala sigil: concentric rings, spokes, rune ticks."""
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=width)
    d.ellipse([cx - r * 0.72, cy - r * 0.72, cx + r * 0.72, cy + r * 0.72],
              outline=color, width=width - 1)
    d.ellipse([cx - r * 0.18, cy - r * 0.18, cx + r * 0.18, cy + r * 0.18],
              outline=color, width=width - 1)
    for i in range(12):
        a = math.pi * i / 6
        x1, y1 = cx + r * 0.72 * math.cos(a), cy + r * 0.72 * math.sin(a)
        x2, y2 = cx + r * math.cos(a), cy + r * math.sin(a)
        d.line([x1, y1, x2, y2], fill=color, width=width - 1)
        # rune tick
        mx, my = cx + r * 0.86 * math.cos(a + 0.12), cy + r * 0.86 * math.sin(a + 0.12)
        d.ellipse([mx - 7, my - 7, mx + 7, my + 7], fill=color)
    for i in range(8):
        a = math.pi * i / 4 + 0.39
        pts = []
        for k in range(8):
            ang = a + math.pi * k / 4
            rr = r * 0.42 if k % 2 == 0 else r * 0.20
            pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
        d.polygon(pts, outline=color, width=3)


# ---------------------------------------------------------------- shots

def shot1():
    """ARRIVAL — giant striped sun, chrome pyramid, traveller, title."""
    arr = sky([(0, (16, 6, 48)), (0.45, (74, 22, 110)),
               (0.75, (190, 70, 130)), (1, (255, 150, 90))])
    arr = add_glow(arr, 540, 1150, 700, (255, 120, 80), 0.9)
    arr = add_glow(arr, 300, 300, 500, (140, 80, 255), 0.7)
    arr = add_glow(arr, 820, 220, 420, (255, 90, 160), 0.55)
    arr = add_stars(arr, 11, 380, ymax=0.55)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    # striped synth sun
    sun_cx, sun_cy, sun_r = 540, 1180, 430
    sun = Image.new("RGB", (W, H), (0, 0, 0))
    sd = ImageDraw.Draw(sun)
    for yy in range(sun_cy - sun_r, sun_cy + sun_r):
        t = (yy - (sun_cy - sun_r)) / (2 * sun_r)
        c = tuple(int(a + (b - a) * t) for a, b in
                  zip((255, 235, 120), (255, 70, 140)))
        sd.line([(0, yy), (W, yy)], fill=c)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse(
        [sun_cx - sun_r, sun_cy - sun_r, sun_cx + sun_r, sun_cy + sun_r],
        fill=255)
    # stripe cuts, widening toward the bottom
    cut = Image.new("L", (W, H), 0)
    cd = ImageDraw.Draw(cut)
    y = sun_cy + 40
    gap = 6
    while y < sun_cy + sun_r:
        cd.rectangle([0, y, W, y + gap], fill=255)
        y += gap + 46
        gap += 7
    mask = Image.composite(Image.new("L", (W, H), 0), mask, cut)
    img.paste(sun, (0, 0), mask)
    # chrome pyramid
    tmp, pmask = chrome_polygon(
        d, [(180, 1420), (540, 880), (900, 1420)])
    img.paste(tmp, (0, 0), pmask)
    d = ImageDraw.Draw(img, "RGBA")
    d.line([540, 880, 540, 1420], fill=(255, 255, 255, 160), width=4)
    d.line([180, 1420, 900, 1420], fill=(255, 200, 230, 120), width=5)
    # ground glow + traveller
    layer = glow_shape((W, H), lambda g: g.ellipse(
        [240, 1380, 840, 1520], fill=(255, 120, 120, 160)), blur=40)
    img = screen(img, layer)
    d = ImageDraw.Draw(img, "RGBA")
    draw_traveller(d, 540, 1560, 430)
    img = traveller_glow(img, 540, 1560, 430)
    title_text(img, "ASTRAL AGE", 150, size=118,
               sub="A  PILOT  IN  EIGHT  VISIONS")
    return img


def shot2():
    """NEBULA RINGS — chrome torus rings over a violet nebula."""
    arr = sky([(0, (8, 4, 38)), (0.5, (52, 16, 96)),
               (1, (120, 40, 130))])
    arr = add_glow(arr, 250, 500, 560, (90, 200, 255), 0.8)
    arr = add_glow(arr, 850, 900, 620, (255, 90, 180), 0.8)
    arr = add_glow(arr, 540, 1500, 500, (150, 90, 255), 0.5)
    arr = add_stars(arr, 22, 520, ymax=1.0)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    # tilted chrome rings (ellipses)
    for (cx, cy, rx, ry, col, wd) in [
            (540, 950, 430, 150, (235, 240, 255), 26),
            (540, 950, 360, 118, (150, 190, 235), 18),
            (540, 950, 500, 178, (255, 170, 220), 12)]:
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry],
                  outline=col, width=wd)
    # glowing core planet
    layer = glow_shape((W, H), lambda g: g.ellipse(
        [440, 850, 640, 1050], fill=(190, 230, 255, 220)), blur=46)
    img = screen(img, layer)
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([455, 865, 625, 1035], fill=(225, 240, 255))
    d.ellipse([470, 880, 560, 970], fill=(255, 255, 255))
    # floating rock + traveller
    tmp, pmask = chrome_polygon(
        d, [(330, 1560), (540, 1470), (760, 1560), (690, 1640), (400, 1640)],
        top=(120, 130, 170), mid=(70, 70, 110), bot=(16, 14, 40))
    img.paste(tmp, (0, 0), pmask)
    d = ImageDraw.Draw(img, "RGBA")
    draw_traveller(d, 540, 1480, 260, rim=(255, 170, 220))
    img = traveller_glow(img, 540, 1480, 260)
    return img


def shot3():
    """CRYSTAL CHOIR — glowing crystals, traveller among them."""
    arr = sky([(0, (4, 20, 44)), (0.55, (16, 80, 110)),
               (1, (120, 40, 120))])
    arr = add_glow(arr, 200, 400, 480, (60, 230, 220), 0.75)
    arr = add_glow(arr, 880, 700, 520, (255, 90, 200), 0.7)
    arr = add_glow(arr, 540, 1700, 500, (90, 160, 255), 0.5)
    arr = add_stars(arr, 33, 300, ymax=0.5)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    crystals = [
        ((120, 1750), (250, 900), (380, 1750), (90, 230, 220)),
        ((330, 1750), (470, 1080), (620, 1750), (255, 120, 210)),
        ((600, 1750), (760, 820), (920, 1750), (140, 200, 255)),
        ((820, 1750), (950, 1150), (1060, 1750), (255, 200, 120)),
        ((40, 1750), (130, 1300), (230, 1750), (180, 120, 255)),
    ]
    for p1, p2, p3, col in crystals:
        tmp, pmask = chrome_polygon(
            d, [p1, p2, p3],
            top=tuple(min(255, c + 90) for c in col), mid=col,
            bot=tuple(c // 4 for c in col))
        img.paste(tmp, (0, 0), pmask)
        d = ImageDraw.Draw(img, "RGBA")
        d.line([p2, ((p1[0] + p3[0]) // 2, 1750)], fill=(255, 255, 255, 170),
               width=3)
    # glow cores
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for (p1, p2, p3, col) in crystals:
        cx, cy = p2
        ld.ellipse([cx - 70, cy - 70, cx + 70, cy + 70],
                   fill=col + (150,))
    img = screen(img, layer.filter(ImageFilter.GaussianBlur(50)))
    d = ImageDraw.Draw(img, "RGBA")
    draw_traveller(d, 540, 1750, 330, rim=(120, 240, 230))
    img = traveller_glow(img, 540, 1750, 330)
    return img


def shot4():
    """THE CAUSEWAY — chrome walkway to a glowing portal ring."""
    arr = sky([(0, (10, 6, 52)), (0.5, (88, 30, 130)),
               (1, (210, 90, 120))])
    arr = add_glow(arr, 540, 620, 480, (255, 150, 90), 0.8)
    arr = add_glow(arr, 540, 1500, 600, (255, 110, 170), 0.5)
    arr = add_stars(arr, 44, 360, ymax=0.55)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    # portal ring
    for r, col, wd in [(300, (255, 220, 140), 22), (258, (255, 255, 255), 10),
                       (340, (255, 120, 200), 8)]:
        d.ellipse([540 - r, 640 - r, 540 + r, 640 + r],
                  outline=col, width=wd)
    layer = glow_shape((W, H), lambda g: g.ellipse(
        [300, 400, 780, 880], fill=(255, 200, 120, 190)), blur=60)
    img = screen(img, layer)
    d = ImageDraw.Draw(img, "RGBA")
    sigil(d, 540, 640, 150, color=(255, 230, 160), width=4)
    # causeway perspective
    d.polygon([(540, 940), (60, 1920), (1020, 1920)], fill=(28, 22, 58))
    for i in range(9):
        t = i / 8
        y = 940 + (1920 - 940) * t * t
        half = 8 + 470 * t * t
        d.line([540 - half, y, 540 + half, y],
               fill=(255, 150, 200, 200), width=max(2, int(3 + 8 * t)))
    d.line([540, 940, 60, 1920], fill=(160, 220, 255, 160), width=4)
    d.line([540, 940, 1020, 1920], fill=(160, 220, 255, 160), width=4)
    # traveller mid-causeway, walking toward the portal
    draw_traveller(d, 540, 1330, 300, rim=(255, 210, 140))
    img = traveller_glow(img, 540, 1330, 300)
    return img


def shot5():
    """THE GREAT SIGIL — huge mandala in the sky, traveller below."""
    arr = sky([(0, (6, 4, 34)), (0.5, (40, 20, 96)),
               (1, (150, 60, 110))])
    arr = add_glow(arr, 540, 700, 700, (255, 190, 110), 0.85)
    arr = add_glow(arr, 180, 300, 420, (120, 120, 255), 0.6)
    arr = add_glow(arr, 900, 300, 420, (255, 100, 170), 0.6)
    arr = add_stars(arr, 55, 480, ymax=1.0)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    # sigil glow + sigil
    layer = glow_shape((W, H), lambda g: g.ellipse(
        [140, 300, 940, 1100], fill=(255, 200, 110, 170)), blur=70)
    img = screen(img, layer)
    d = ImageDraw.Draw(img, "RGBA")
    sigil(d, 540, 700, 380, color=(255, 220, 140), width=10)
    sigil(d, 540, 700, 210, color=(255, 240, 200), width=6)
    # horizon ridge
    d.polygon([(0, 1560), (280, 1420), (560, 1540), (820, 1430),
               (1080, 1560), (1080, 1920), (0, 1920)], fill=(14, 10, 34))
    d.line([(0, 1560), (280, 1420), (560, 1540), (820, 1430), (1080, 1560)],
           fill=(255, 190, 120, 170), width=4)
    draw_traveller(d, 540, 1700, 380, rim=(255, 220, 150))
    img = traveller_glow(img, 540, 1700, 380)
    return img


def shot6():
    """CHROME WORLD — giant ringed chrome planet, traveller on a ridge."""
    arr = sky([(0, (20, 8, 52)), (0.5, (120, 40, 120)),
               (1, (255, 130, 110))])
    arr = add_glow(arr, 540, 300, 500, (255, 120, 150), 0.7)
    arr = add_glow(arr, 200, 1400, 500, (140, 90, 255), 0.5)
    arr = add_stars(arr, 66, 380, ymax=0.5)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    # planet: chrome disc with band shading
    px, py, pr = 540, 1080, 560
    disc = Image.new("RGB", (W, H), (0, 0, 0))
    dd = ImageDraw.Draw(disc)
    for yy in range(py - pr, py + pr):
        t = (yy - (py - pr)) / (2 * pr)
        c = tuple(int(a + (b - a) * t) for a, b in
                  zip((250, 245, 255), (70, 80, 130)))
        band = 1.0 + 0.12 * math.sin(t * math.pi * 9)
        c = tuple(max(0, min(255, int(v * band))) for v in c)
        dd.line([(0, yy), (W, yy)], fill=c)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse(
        [px - pr, py - pr, px + pr, py + pr], fill=255)
    img.paste(disc, (0, 0), mask)
    d = ImageDraw.Draw(img, "RGBA")
    # rings
    d.ellipse([60, 980, 1020, 1180], outline=(255, 200, 220), width=16)
    d.ellipse([120, 1010, 960, 1150], outline=(200, 230, 255), width=8)
    # ridge + traveller silhouette against the planet
    d.polygon([(0, 1620), (300, 1520), (620, 1600), (900, 1500),
               (1080, 1600), (1080, 1920), (0, 1920)], fill=(12, 9, 30))
    d.line([(0, 1620), (300, 1520), (620, 1600), (900, 1500), (1080, 1600)],
           fill=(255, 170, 200, 160), width=4)
    draw_traveller(d, 420, 1640, 340, rim=(255, 190, 220))
    img = traveller_glow(img, 420, 1640, 340)
    return img


def shot7():
    """GRID SUNSET — synthwave grid floor, striped sun, chrome obelisk."""
    arr = sky([(0, (12, 4, 44)), (0.5, (90, 24, 120)),
               (1, (255, 110, 90))])
    arr = add_glow(arr, 540, 900, 600, (255, 120, 90), 0.8)
    arr = add_stars(arr, 77, 320, ymax=0.45)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    # striped sun
    sun_cx, sun_cy, sun_r = 540, 880, 360
    sun = Image.new("RGB", (W, H), (0, 0, 0))
    sd = ImageDraw.Draw(sun)
    for yy in range(sun_cy - sun_r, sun_cy + sun_r):
        t = (yy - (sun_cy - sun_r)) / (2 * sun_r)
        c = tuple(int(a + (b - a) * t) for a, b in
                  zip((255, 240, 130), (255, 60, 150)))
        sd.line([(0, yy), (W, yy)], fill=c)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse(
        [sun_cx - sun_r, sun_cy - sun_r, sun_cx + sun_r, sun_cy + sun_r],
        fill=255)
    cut = Image.new("L", (W, H), 0)
    cd = ImageDraw.Draw(cut)
    y = sun_cy + 30
    gap = 5
    while y < sun_cy + sun_r:
        cd.rectangle([0, y, W, y + gap], fill=255)
        y += gap + 40
        gap += 6
    mask = Image.composite(Image.new("L", (W, H), 0), mask, cut)
    img.paste(sun, (0, 0), mask)
    d = ImageDraw.Draw(img, "RGBA")
    # grid floor
    horizon = 1180
    d.rectangle([0, horizon, W, H], fill=(16, 6, 40))
    for i in range(-10, 11):
        x_bot = 540 + i * 130
        x_top = 540 + i * 22
        d.line([x_top, horizon, x_bot, H], fill=(255, 80, 200, 200),
               width=3)
    y = horizon
    step = 14
    while y < H:
        d.line([0, y, W, y], fill=(90, 220, 255, 190), width=3)
        y += step
        step = int(step * 1.35) + 2
    # chrome obelisk
    tmp, pmask = chrome_polygon(
        d, [(430, 1180), (540, 700), (650, 1180)])
    img.paste(tmp, (0, 0), pmask)
    d = ImageDraw.Draw(img, "RGBA")
    d.line([540, 700, 540, 1180], fill=(255, 255, 255, 170), width=4)
    # traveller reaching toward the sun
    draw_traveller(d, 760, 1560, 360, rim=(255, 150, 120))
    img = traveller_glow(img, 760, 1560, 360)
    return img


def shot8():
    """REMEMBERED — the traveller returns, glowing, crowned by nebula."""
    arr = sky([(0, (24, 10, 64)), (0.45, (110, 40, 140)),
               (0.8, (230, 100, 130)), (1, (255, 190, 120))])
    arr = add_glow(arr, 540, 500, 650, (255, 210, 130), 0.95)
    arr = add_glow(arr, 220, 1200, 520, (255, 110, 190), 0.6)
    arr = add_glow(arr, 880, 1200, 520, (120, 200, 255), 0.6)
    arr = add_stars(arr, 88, 520, ymax=0.8)
    img = finish(arr)
    d = ImageDraw.Draw(img, "RGBA")
    # nebula crown: ring of glow orbs above the traveller
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for i in range(9):
        a = math.pi * (0.15 + 0.7 * i / 8)
        ox = 540 + 300 * math.cos(math.pi - a)
        oy = 700 - 230 * math.sin(a)
        col = [(255, 210, 120), (255, 120, 200), (140, 220, 255)][i % 3]
        ld.ellipse([ox - 46, oy - 46, ox + 46, oy + 46], fill=col + (200,))
    img = screen(img, layer.filter(ImageFilter.GaussianBlur(40)))
    d = ImageDraw.Draw(img, "RGBA")
    sigil(d, 540, 680, 260, color=(255, 230, 160), width=8)
    # ground
    d.polygon([(0, 1620), (1080, 1620), (1080, 1920), (0, 1920)],
              fill=(18, 10, 40))
    d.line([0, 1620, 1080, 1620], fill=(255, 200, 140, 150), width=4)
    # the traveller, larger now, gold-rimmed, remembered
    draw_traveller(d, 540, 1640, 560, rim=(255, 220, 140),
                   cloak=(30, 22, 52))
    img = traveller_glow(img, 540, 1640, 560)
    title_text(img, "ASTRAL AGE", 150, size=118,
               sub="EPISODE ONE  ·  THE FIRST SIGIL")
    return img


SHOTS = [shot1, shot2, shot3, shot4, shot5, shot6, shot7, shot8]

# ---------------------------------------------------------------- audio

def synth_audio(path):
    """Original 60 s ambient track: slow pad chords, pentatonic plucks,
    soft sub bass. 44.1 kHz stereo 16-bit WAV. No samples, all sines."""
    sr = 44100
    n = int(DURATION * sr)
    t = np.arange(n, dtype=np.float32) / sr
    out = np.zeros((n, 2), dtype=np.float32)
    # chord roots (Hz): Am9 - Fmaj7 - Cmaj7 - G6, 15 s each
    chords = [
        [110.00, 164.81, 196.00, 246.94, 293.66],   # A2 C#? Am9 colours
        [87.31, 130.81, 174.61, 220.00, 261.63],    # Fmaj7
        [130.81, 164.81, 196.00, 246.94, 293.66],   # Cmaj7
        [98.00, 146.83, 196.00, 246.94, 293.66],    # G6
    ]
    chords[0][1] = 130.81  # Am9: A C E G B -> use A2 C3 E3 G3 B3
    chords[0] = [110.00, 130.81, 164.81, 196.00, 246.94]
    for ci, chord in enumerate(chords):
        start = int(ci * 15 * sr)
        end = min(n, int((ci + 1) * 15 * sr))
        seg = np.arange(end - start, dtype=np.float32) / sr
        env = np.minimum(1.0, seg / 4.0) * np.minimum(
            1.0, (15 - seg) / 4.0 + 0.15)
        env = np.clip(env, 0, 1)
        pad = np.zeros(end - start, dtype=np.float32)
        for j, f in enumerate(chord):
            det = 1.0 + (0.0015 if j % 2 else -0.0015)
            pad += (0.20 / (j + 1)) * np.sin(2 * np.pi * f * det * seg)
            pad += 0.05 * np.sin(2 * np.pi * f * 2 * seg)
        # slow shimmer
        pad *= 0.85 + 0.15 * np.sin(2 * np.pi * 0.08 * seg + ci)
        out[start:end, 0] += pad * env * 0.5
        out[start:end, 1] += pad * env * 0.5
        # sub bass on the root
        out[start:end, 0] += 0.16 * env * np.sin(
            2 * np.pi * chord[0] / 2 * seg)
        out[start:end, 1] += 0.16 * env * np.sin(
            2 * np.pi * chord[0] / 2 * seg)
    # pentatonic plucks, one every ~1.9 s, alternating channels
    scale = [440.00, 523.25, 587.33, 659.25, 783.99, 880.00, 1046.50]
    rng = random.Random(7)
    note_t = 1.2
    k = 0
    while note_t < DURATION - 1.0:
        f = scale[rng.randrange(len(scale))] * rng.choice([1, 1, 2])
        start = int(note_t * sr)
        ln = int(2.2 * sr)
        end = min(n, start + ln)
        seg = np.arange(end - start, dtype=np.float32) / sr
        decay = np.exp(-seg * 2.2)
        tone = np.sin(2 * np.pi * f * seg) + 0.3 * np.sin(
            2 * np.pi * f * 2 * seg)
        ch = k % 2
        out[start:end, ch] += 0.14 * decay * tone
        out[start:end, 1 - ch] += 0.05 * decay * tone
        note_t += rng.uniform(1.6, 2.4)
        k += 1
    # overall fade in/out + soft limit
    fade = np.minimum(1.0, t / 2.0) * np.minimum(1.0, (DURATION - t) / 3.0)
    out *= fade[:, None]
    peak = np.max(np.abs(out))
    if peak > 0.9:
        out *= 0.9 / peak
    pcm = (np.clip(out, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


# ---------------------------------------------------------------- assemble

def run(cmd):
    print("+", " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-2000:])
        print(r.stderr[-3000:])
        raise SystemExit(f"command failed ({r.returncode}): {cmd[0]}")
    return r


def main():
    work = os.path.join(HERE, "frames")
    os.makedirs(work, exist_ok=True)
    shots = []
    for i, fn in enumerate(SHOTS):
        p = os.path.join(work, f"shot-{i}.png")
        print(f"rendering shot {i + 1}/8 ...")
        fn().save(p)
        shots.append(p)
    audio = os.path.join(work, "audio.wav")
    print("synthesising audio ...")
    synth_audio(audio)

    # ffmpeg: slow zoom per shot + 0.6 s crossfades, 60.0 s total
    shot_len = 8.05
    fade = 0.6
    inputs, filt = [], []
    for i, p in enumerate(shots):
        inputs += ["-loop", "1", "-t", str(shot_len), "-i", p]
        filt.append(
            f"[{i}:v]zoompan=z='min(zoom+0.00045,1.10)':d={int(shot_len * FPS)}"
            f":s={W}x{H}:fps={FPS},format=yuv420p[v{i}]")
    cur = "v0"
    off = shot_len - fade
    for i in range(1, N_SHOTS):
        filt.append(
            f"[{cur}][v{i}]xfade=transition=fade:duration={fade}"
            f":offset={off:.2f}[x{i}]")
        cur = f"x{i}"
        off += shot_len - fade
    filt.append(f"[{cur}]trim=duration={DURATION},setpts=PTS-STARTPTS[vout]")
    video = os.path.join(HERE, "video.mp4")
    cmd = ["ffmpeg", "-v", "error", "-y"] + inputs + [
        "-i", audio, "-filter_complex", ";".join(filt),
        "-map", "[vout]", "-map", f"{N_SHOTS}:a",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", "-t", str(DURATION), video]
    run(cmd)
    print(video)
    return video


if __name__ == "__main__":
    main()
