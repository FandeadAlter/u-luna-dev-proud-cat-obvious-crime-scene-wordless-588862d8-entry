#!/usr/bin/env python3
"""Proud Cat, Obvious Crime Scene -- a wordless picture, drawn in code.

A smug orange cat sits upright like a statue beside an overturned
flowerpot. Soil arcs across the rug, a trail of pawprints loops away
from the mess and curves right back to the cat, and one green leaf
rests on its head like a crown. Serene closed eyes. No text anywhere.

Standard library only: a small signed-distance rasterizer with
anti-aliased edges renders a deterministic 1024x1024 PNG, encoded by
hand with zlib/struct.
"""

import math
import os
import struct
import zlib

W = H = 1024


def hx(s):
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


# --- palette -------------------------------------------------------------
WALL = hx("f6e3bd")
WALL_SOFT = hx("fbeed2")
FLOOR = hx("e0a26b")
FLOOR_DARK = hx("cd8a52")
RUG = hx("2e7d74")
RUG_RING = hx("f2d492")
CAT = hx("f59a3c")
CAT_DARK = hx("d96f22")
CAT_DEEP = hx("b9551a")
CREAM = hx("fff1d6")
PINK = hx("f2a0a5")
INK = hx("4a2c1a")
POT = hx("c85a3a")
POT_DARK = hx("a8452a")
POT_RIM = hx("dd7350")
SOIL = hx("5b3a29")
SOIL_DARK = hx("422818")
LEAF = hx("4e9b47")
LEAF_DARK = hx("35703a")
STEM = hx("3f7d3a")
BLUSH = hx("f6b17a")
WHITE = hx("fffaf0")


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def blend(self, x, y, color, a):
        if a <= 0.0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        if a > 1.0:
            a = 1.0
        i = (y * self.w + x) * 3
        ia = 1.0 - a
        self.px[i] = int(self.px[i] * ia + color[0] * a)
        self.px[i + 1] = int(self.px[i + 1] * ia + color[1] * a)
        self.px[i + 2] = int(self.px[i + 2] * ia + color[2] * a)

    def shape(self, bbox, sdf, color, alpha=1.0):
        """Fill where sdf(x, y) <= 0, anti-aliased over ~1px."""
        x0 = max(0, int(math.floor(bbox[0])))
        y0 = max(0, int(math.floor(bbox[1])))
        x1 = min(self.w - 1, int(math.ceil(bbox[2])))
        y1 = min(self.h - 1, int(math.ceil(bbox[3])))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d = sdf(x + 0.5, y + 0.5)
                if d < 0.5:
                    self.blend(x, y, color, alpha * min(1.0, 0.5 - d))

    def rect(self, x0, y0, x1, y1, color, alpha=1.0):
        self.shape((x0, y0, x1, y1),
                   lambda x, y: max(x0 - x, x - x1, y0 - y, y - y1),
                   color, alpha)

    def circle(self, cx, cy, r, color, alpha=1.0):
        self.shape((cx - r, cy - r, cx + r, cy + r),
                   lambda x, y: math.hypot(x - cx, y - cy) - r,
                   color, alpha)

    def ellipse(self, cx, cy, a, b, color, rot=0.0, alpha=1.0):
        c, s = math.cos(rot), math.sin(rot)
        m = min(a, b)
        ext = max(a, b)

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            u = (dx * c + dy * s) / a
            v = (-dx * s + dy * c) / b
            return (math.hypot(u, v) - 1.0) * m

        self.shape((cx - ext, cy - ext, cx + ext, cy + ext), sdf, color, alpha)

    def polygon(self, pts, color, alpha=1.0):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        n = len(pts)

        def sdf(x, y):
            inside = False
            best = 1e18
            for i in range(n):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % n]
                # distance to segment
                vx, vy = bx - ax, by - ay
                t = ((x - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy or 1)
                t = max(0.0, min(1.0, t))
                d = math.hypot(x - (ax + t * vx), y - (ay + t * vy))
                if d < best:
                    best = d
                if (ay > y) != (by > y):
                    if x < (bx - ax) * (y - ay) / (by - ay) + ax:
                        inside = not inside
            return -best if inside else best

        self.shape((min(xs), min(ys), max(xs), max(ys)), sdf, color, alpha)

    def capsule(self, ax, ay, bx, by, r, color, alpha=1.0):
        vx, vy = bx - ax, by - ay
        vv = vx * vx + vy * vy or 1

        def sdf(x, y):
            t = max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / vv))
            return math.hypot(x - (ax + t * vx), y - (ay + t * vy)) - r

        self.shape((min(ax, bx) - r, min(ay, by) - r,
                    max(ax, bx) + r, max(ay, by) + r), sdf, color, alpha)

    def curve(self, p0, p1, p2, r, color, alpha=1.0, steps=48):
        """Thick quadratic-bezier stroke."""
        for i in range(steps + 1):
            t = i / steps
            u = 1 - t
            x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
            y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
            self.circle(x, y, r, color, alpha)


def bez(p0, p1, p2, t):
    u = 1 - t
    return (u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
            u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1])


def pawprint(cv, cx, cy, size, rot, color, alpha=0.92):
    """One muddy pawprint: main pad plus four toes, rotated as a group."""
    c, s = math.cos(rot), math.sin(rot)

    def place(u, v):
        return cx + u * c - v * s, cy + u * s + v * c

    x, y = place(0, size * 0.22)
    cv.ellipse(x, y, size * 0.48, size * 0.40, color, rot, alpha)
    for u, v, r in ((-0.58, -0.28, 0.22), (-0.20, -0.52, 0.24),
                    (0.20, -0.52, 0.24), (0.58, -0.28, 0.22)):
        x, y = place(u * size, v * size)
        cv.ellipse(x, y, r * size, r * size * 1.25, color, rot, alpha)


def leaf(cv, cx, cy, length, width, rot, color=LEAF, vein=LEAF_DARK):
    """A simple pointed leaf along direction rot, with a centre vein."""
    c, s = math.cos(rot), math.sin(rot)
    pts = []
    for i in range(25):
        t = i / 24
        u = (t - 0.5) * length
        v = math.sin(math.pi * t) ** 0.8 * width
        pts.append((cx + u * c - v * s, cy + u * s + v * c))
    for i in range(24, -1, -1):
        t = i / 24
        u = (t - 0.5) * length
        v = -math.sin(math.pi * t) ** 0.8 * width
        pts.append((cx + u * c - v * s, cy + u * s + v * c))
    cv.polygon(pts, color)
    tip = (cx + length * 0.46 * c, cy + length * 0.46 * s)
    base = (cx - length * 0.46 * c, cy - length * 0.46 * s)
    cv.capsule(base[0], base[1], tip[0], tip[1], 3.2, vein)


def draw():
    cv = Canvas(W, H)

    # ---- room ---------------------------------------------------------
    cv.rect(0, 0, W, H, WALL)
    # soft arch of light behind the cat, like a spotlight of innocence
    cv.ellipse(655, 430, 300, 400, WALL_SOFT)
    cv.rect(355, 430, 955, 700, WALL_SOFT)
    # crooked picture frame on the wall (collateral damage)
    cv.polygon([(96, 128), (300, 104), (316, 268), (112, 292)], POT_DARK)
    cv.polygon([(116, 146), (282, 126), (294, 250), (128, 270)], hx("bfe0d8"))
    cv.circle(238, 176, 26, hx("f2c14e"))          # little sun in the picture
    cv.polygon([(128, 270), (196, 196), (246, 244), (294, 250)], LEAF)
    # floor
    cv.rect(0, 692, W, H, FLOOR)
    cv.rect(0, 692, W, 706, FLOOR_DARK)
    for i, y in enumerate((760, 838, 922)):
        cv.rect(0, y, W, y + 5, FLOOR_DARK, alpha=0.45)
    # rug
    cv.ellipse(512, 862, 470, 138, RUG)
    cv.ellipse(512, 862, 428, 116, RUG_RING, alpha=0.55)
    cv.ellipse(512, 862, 396, 102, RUG)

    # ---- spilled soil: an arc from the pot across the rug -------------
    soil_pts = []
    top = [(330, 742), (425, 706), (525, 712), (605, 752), (620, 798)]
    bot = [(575, 862), (470, 892), (365, 872), (298, 800)]
    cv.polygon(top + bot, SOIL)
    cv.ellipse(440, 790, 155, 58, SOIL_DARK, rot=0.06, alpha=0.5)
    cv.ellipse(415, 758, 120, 40, hx('7a5138'), rot=0.05, alpha=0.8)
    cv.ellipse(540, 800, 90, 34, SOIL, rot=-0.1)
    for bx, by, ba, bb in ((352, 772, 62, 44), (452, 742, 84, 40),
                           (548, 768, 66, 42), (500, 838, 92, 40),
                           (402, 842, 66, 34)):
        cv.ellipse(bx, by, ba, bb, SOIL)
    cv.ellipse(438, 776, 118, 44, hx('6e4a33'), rot=0.04, alpha=0.85)
    # scattered crumbs (deterministic pseudo-scatter)
    for i in range(30):
        a = i * 2.39996                      # golden angle
        rr = 20 + (i * 37) % 165
        x = 455 + math.cos(a) * rr * 1.25
        y = 790 + math.sin(a) * rr * 0.34
        cv.circle(x, y, 3 + (i * 13) % 7, SOIL_DARK if i % 3 else SOIL)

    # ---- overturned flowerpot, lying on its side ----------------------
    # body: trapezoid tipped over, mouth facing right toward the soil
    cv.polygon([(150, 640), (318, 688), (318, 812), (150, 838)], POT)
    cv.polygon([(150, 640), (318, 688), (318, 726), (150, 700)], POT_RIM,
               alpha=0.65)
    # base (left end) and rim (right end)
    cv.ellipse(152, 739, 30, 100, POT_DARK)
    cv.ellipse(152, 739, 18, 82, POT)
    cv.ellipse(322, 750, 34, 66, POT_RIM)
    cv.ellipse(326, 750, 24, 54, SOIL_DARK)      # soil still in the mouth
    cv.ellipse(330, 736, 15, 30, SOIL)
    # crack lines on the pot
    cv.capsule(196, 688, 232, 736, 3.5, POT_DARK)
    cv.capsule(232, 736, 214, 786, 3.5, POT_DARK)
    cv.capsule(232, 736, 272, 758, 3.5, POT_DARK)
    # the plant, sprawled out of the pot across the floor
    cv.curve((330, 740), (420, 690), (520, 700), 6, STEM)
    cv.curve((330, 762), (430, 800), (540, 782), 6, STEM)
    leaf(cv, 452, 678, 88, 27, -0.5)
    leaf(cv, 545, 692, 92, 28, 0.25)
    leaf(cv, 470, 828, 80, 24, 0.55)
    leaf(cv, 392, 726, 78, 25, -1.15)
    leaf(cv, 588, 762, 84, 27, -0.15)

    # ---- pawprint trail: away from the mess, looping back to the cat --
    # (x, y, heading) -- away from the soil, looping back toward the paws
    trail = [(468, 864, -1.97), (380, 900, -2.00), (298, 938, 2.54),
             (326, 970, 1.53), (424, 966, 1.33), (508, 950, 1.12)]
    for i, (x, y, heading) in enumerate(trail):
        side = 13 if i % 2 else -13          # alternating gait offset
        x += math.cos(heading) * side
        y += math.sin(heading) * side
        pawprint(cv, x, y, 33, heading, hx("33200f"), alpha=0.95)

    # ---- the cat: sitting upright like a statue -----------------------
    cx = 672
    # haunches and torso
    cv.ellipse(cx, 812, 168, 118, CAT)
    cv.ellipse(cx, 648, 138, 188, CAT)
    # side stripes
    for sx, sy in ((-126, 664), (-132, 722), (126, 664), (132, 722)):
        cv.capsule(cx + sx, sy, cx + sx * 0.74, sy + 9, 9, CAT_DARK)
    # cream chest, puffed out with pride
    cv.ellipse(cx, 664, 82, 128, CREAM)
    # one muddy pawprint on the chest: the smoking gun
    pawprint(cv, cx + 32, 636, 31, 0.5, SOIL, alpha=0.8)

    # tail curled around the base, in front, tip cream
    for r, col in ((39, CAT_DEEP), (33, CAT)):
        cv.curve((cx + 158, 806), (cx + 238, 902), (cx + 70, 930), r, col)
        cv.curve((cx + 70, 930), (cx - 96, 942), (cx - 176, 896), r, col)
    for tx, ty in ((cx + 204, 880), (cx + 140, 918), (cx + 30, 934),
                   (cx - 84, 928)):
        cv.capsule(tx, ty - 24, tx + 8, ty + 24, 9, CAT_DARK)
    cv.circle(cx - 176, 896, 33, CREAM)            # cream tail tip


    # front legs, perfectly parallel, cream paws neatly together
    for dx in (-46, 46):
        cv.capsule(cx + dx, 724, cx + dx, 878, 37, CAT_DEEP)
        cv.capsule(cx + dx, 724, cx + dx, 878, 32, CAT)
        cv.ellipse(cx + dx, 892, 44, 28, CAT_DEEP)
        cv.ellipse(cx + dx, 890, 40, 25, CREAM)
        cv.capsule(cx + dx - 14, 878, cx + dx - 14, 900, 3.6, CAT_DEEP)
        cv.capsule(cx + dx + 14, 878, cx + dx + 14, 900, 3.6, CAT_DEEP)
    # soil dusting on the guilty paws
    for dx in (-46, 46):
        for ox, oy, r in ((-18, 4, 6), (2, -3, 7), (19, 5, 5)):
            cv.circle(cx + dx + ox, 890 + oy, r, SOIL_DARK, alpha=0.65)

    # ears
    cv.polygon([(cx - 128, 372), (cx - 158, 216), (cx - 38, 296)], CAT)
    cv.polygon([(cx + 128, 372), (cx + 158, 216), (cx + 38, 296)], CAT)
    cv.polygon([(cx - 112, 344), (cx - 132, 252), (cx - 58, 302)], PINK)
    cv.polygon([(cx + 112, 344), (cx + 132, 252), (cx + 58, 302)], PINK)

    # head, chin high
    cv.ellipse(cx, 402, 152, 138, CAT)
    cv.ellipse(cx - 96, 452, 62, 52, CAT)          # cheeks
    cv.ellipse(cx + 96, 452, 62, 52, CAT)
    # forehead stripes
    for dx, ln in ((-52, 44), (0, 54), (52, 44)):
        cv.capsule(cx + dx, 282, cx + dx, 282 + ln, 9, CAT_DARK)
    # cream muzzle
    cv.ellipse(cx, 478, 84, 56, CREAM)
    # serene closed eyes: calm upward arcs, utterly unbothered
    cv.curve((cx - 102, 420), (cx - 66, 392), (cx - 30, 420), 8.5, INK)
    cv.curve((cx + 30, 420), (cx + 66, 392), (cx + 102, 420), 8.5, INK)
    # raised, satisfied brows
    cv.curve((cx - 100, 372), (cx - 66, 356), (cx - 34, 370), 6, CAT_DEEP)
    cv.curve((cx + 34, 370), (cx + 66, 356), (cx + 100, 372), 6, CAT_DEEP)
    # nose and a tiny smug smile
    cv.polygon([(cx - 17, 452), (cx + 17, 452), (cx, 472)], PINK)
    cv.curve((cx, 472), (cx - 4, 492), (cx - 30, 492), 6, INK)
    cv.curve((cx, 472), (cx + 4, 492), (cx + 30, 492), 6, INK)
    # blush
    cv.ellipse(cx - 112, 472, 30, 17, BLUSH, alpha=0.8)
    cv.ellipse(cx + 112, 472, 30, 17, BLUSH, alpha=0.8)
    # whiskers
    for sgn in (-1, 1):
        for dy, tilt in ((-16, -14), (2, 0), (20, 14)):
            cv.capsule(cx + sgn * 62, 466 + dy,
                       cx + sgn * 196, 466 + dy + tilt, 3.6, INK, alpha=0.45)

    # the leaf crown, worn at a jaunty angle
    leaf(cv, cx + 38, 252, 168, 52, -0.42)
    cv.capsule(cx - 34, 282, cx - 58, 306, 5, STEM)

    # proud little sparkles
    for sx, sy, r in ((cx - 216, 300, 17), (cx + 224, 352, 13),
                      (cx + 196, 238, 11)):
        cv.polygon([(sx, sy - r), (sx + r * 0.28, sy - r * 0.28),
                    (sx + r, sy), (sx + r * 0.28, sy + r * 0.28),
                    (sx, sy + r), (sx - r * 0.28, sy + r * 0.28),
                    (sx - r, sy), (sx - r * 0.28, sy - r * 0.28)],
                   hx("f2c14e"))

    return cv


def png_bytes(cv):
    raw = bytearray()
    stride = cv.w * 3
    for y in range(cv.h):
        raw.append(0)
        raw += cv.px[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", cv.w, cv.h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    data = png_bytes(draw())
    out = "/output/entry.png" if os.path.isdir("/output") else "./entry.png"
    with open(out, "wb") as f:
        f.write(data)
    print(f"{out} {len(data)} bytes {W}x{H}")


if __name__ == "__main__":
    main()
