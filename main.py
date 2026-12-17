"""500 Grams, Overhead — one 1024x1024 picture, pure stdlib.

A tiny flour-dusted kitchen robot holds a hilariously lopsided
sourdough loaf overhead like a weightlifter: knees buckling, feet
sliding apart in the flour, beaming up at the drooping lobe.
Rendered with a small scanline rasteriser at 2x supersampling,
then box-downsampled. Deterministic: every speckle comes from a
seeded LCG, no clock, no randomness module, no files read.
Writes /output/entry.png (falls back to ./entry.png locally).
"""

import math
import os
import struct
import zlib

W = 1024
SS = 2
S = W * SS


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self):
        self.px = bytearray(S * S * 3)

    def set(self, x, y, col, alpha=1.0):
        if 0 <= x < S and 0 <= y < S:
            i = (y * S + x) * 3
            if alpha >= 1.0:
                self.px[i], self.px[i + 1], self.px[i + 2] = col
            else:
                for k in range(3):
                    self.px[i + k] = int(self.px[i + k] * (1 - alpha) + col[k] * alpha)

    def hline(self, x0, x1, y, col, alpha=1.0):
        if y < 0 or y >= S:
            return
        x0 = max(0, x0)
        x1 = min(S - 1, x1)
        if x1 < x0:
            return
        if alpha >= 1.0:
            row = bytes(col) * (x1 - x0 + 1)
            i = (y * S + x0) * 3
            self.px[i:i + len(row)] = row
        else:
            for x in range(x0, x1 + 1):
                self.set(x, y, col, alpha)

    def rect(self, x, y, w, h, col, alpha=1.0):
        for yy in range(int(y * SS), int((y + h) * SS)):
            self.hline(int(x * SS), int((x + w) * SS) - 1, yy, col, alpha)

    def grad_rect(self, x, y, w, h, top, bottom):
        y0, y1 = int(y * SS), int((y + h) * SS)
        for yy in range(y0, y1):
            t = (yy - y0) / max(1, y1 - y0 - 1)
            self.hline(int(x * SS), int((x + w) * SS) - 1, yy, mix(top, bottom, t))

    def ellipse(self, cx, cy, rx, ry, col, alpha=1.0):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        y0, y1 = int(cy - ry), int(cy + ry)
        for yy in range(y0, y1 + 1):
            t = (yy - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self.hline(int(cx - dx), int(cx + dx), yy, col, alpha)

    def poly(self, pts, col, alpha=1.0):
        p = [(x * SS, y * SS) for x, y in pts]
        ys = [q[1] for q in p]
        for yy in range(int(min(ys)), int(max(ys)) + 1):
            nodes = []
            for i in range(len(p)):
                x0, y0 = p[i]
                x1, y1 = p[(i + 1) % len(p)]
                if (y0 <= yy < y1) or (y1 <= yy < y0):
                    nodes.append(x0 + (yy - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.hline(int(nodes[i]), int(nodes[i + 1]), yy, col, alpha)

    def capsule(self, x0, y0, x1, y1, r, col, alpha=1.0):
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist / max(2.0, r * 0.45)))
        for i in range(steps + 1):
            t = i / steps
            self.ellipse(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, r, col, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, r, col, alpha=1.0):
        steps = max(8, int(abs(a1 - a0) * max(rx, ry) / max(2.0, r * 0.5)))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            self.ellipse(cx + rx * math.cos(a), cy + ry * math.sin(a), r, r, col, alpha)

    def rrect(self, x, y, w, h, r, col, alpha=1.0):
        self.rect(x + r, y, w - 2 * r, h, col, alpha)
        self.rect(x, y + r, w, h - 2 * r, col, alpha)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.ellipse(cx, cy, r, r, col, alpha)


# 5x7 bitmap glyphs for the recipe chalkboard digits.
GLYPH = {
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11111", "00010", "00100", "00010", "00001", "10001", "01110"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "g": ["00000", "01111", "10001", "10001", "01111", "00001", "01110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "m": ["00000", "11010", "10101", "10101", "10101", "10101", "10101"],
    "i": ["00100", "00000", "01100", "00100", "00100", "00100", "01110"],
    "n": ["00000", "10110", "11001", "10001", "10001", "10001", "10001"],
    "°": ["01100", "10010", "10010", "01100", "00000", "00000", "00000"],
}


def text(cv, x, y, s, scale, col):
    cx = x
    for ch in s:
        glyph = GLYPH.get(ch)
        if glyph:
            for row_i, row in enumerate(glyph):
                for col_i, bit in enumerate(row):
                    if bit == "1":
                        cv.rect(cx + col_i * scale, y + row_i * scale,
                                scale, scale, col)
        cx += 6 * scale


class Lcg:
    def __init__(self, seed):
        self.state = seed

    def next(self):
        self.state = (self.state * 1103515245 + 12345) % (1 << 31)
        return self.state / (1 << 31)


# Palette
TEAL_D = (38, 92, 96)
TEAL = (76, 134, 130)
SKY = (178, 222, 208)
CREAM = (250, 238, 214)
PEACH = (244, 205, 160)
WOOD = (166, 106, 66)
WOOD_D = (128, 78, 46)
CORAL = (224, 112, 96)
CORAL_D = (196, 70, 58)
MINT = (168, 216, 196)
MINT_D = (104, 168, 148)
INK = (43, 48, 58)
WHITE = (255, 252, 244)
CRUST_D = (152, 98, 60)
CRUST = (200, 134, 72)
CRUST_L = (228, 170, 102)
CRUMB = (246, 220, 170)
FLOUR = (255, 250, 238)
GOLD = (244, 183, 64)
PINK = (244, 150, 140)


def background(cv):
    cv.grad_rect(0, 0, W, W, TEAL, TEAL_D)
    # Faint kitchen tiles on the side walls.
    for yy in range(90, 800, 86):
        cv.rect(0, yy, 200, 3, WHITE, 0.10)
        cv.rect(824, yy, 200, 3, WHITE, 0.10)
    for xx in (66, 132, 890, 956):
        cv.rect(xx, 0, 3, 812, WHITE, 0.08)
    # Arched window of warm light behind the pair.
    cv.ellipse(512, 372, 300, 300, SKY)
    cv.rect(212, 372, 600, 458, SKY)
    cv.ellipse(512, 470, 242, 330, (214, 240, 220), 0.8)
    cv.ellipse(512, 520, 168, 250, (238, 248, 226), 0.8)
    cv.arc(512, 372, 300, 300, math.pi, 2 * math.pi, 7, WOOD_D)
    cv.rect(205, 372, 14, 458, WOOD_D)
    cv.rect(805, 372, 14, 458, WOOD_D)
    cv.rect(219, 618, 586, 8, WOOD_D, 0.35)
    cv.rect(362, 372, 7, 458, WOOD_D, 0.22)
    cv.rect(655, 372, 7, 458, WOOD_D, 0.22)
    # Floor boards and rug.
    cv.grad_rect(0, 812, W, 212, WOOD, WOOD_D)
    for i in range(6):
        cv.rect(0, 846 + i * 34, W, 3, WOOD_D, 0.55)
        for xx in (140 + (i % 3) * 210, 520 + (i % 2) * 260, 880 - (i % 3) * 120):
            cv.rect(xx, 814 + i * 34, 3, 32, WOOD_D, 0.45)
    cv.ellipse(512, 918, 360, 74, CORAL)
    cv.ellipse(512, 918, 318, 60, (232, 138, 116))
    cv.ellipse(512, 918, 268, 46, CORAL)
    for i in range(28):
        a = i / 28 * 2 * math.pi
        cv.ellipse(512 + math.cos(a) * 292, 918 + math.sin(a) * 53,
                   7, 4, CREAM, 0.8)


def chalkboard(cv):
    cv.rrect(36, 44, 196, 164, 12, WOOD_D)
    cv.rrect(47, 55, 174, 142, 8, (44, 74, 72))
    text(cv, 66, 68, "500g", 5, WHITE)
    text(cv, 66, 110, "230°C", 5, (255, 224, 150))
    text(cv, 66, 152, "38min", 5, WHITE)


def flour_sack(cv):
    cv.poly([(84, 830), (208, 830), (226, 952), (66, 952)], (232, 216, 188))
    cv.poly([(84, 830), (208, 830), (214, 866), (78, 866)], (206, 184, 150))
    cv.ellipse(146, 828, 58, 22, FLOUR)
    cv.ellipse(124, 814, 34, 18, WHITE)
    cv.ellipse(172, 818, 28, 15, WHITE)
    # Wheat stalk printed on the sack.
    cv.capsule(146, 946, 146, 884, 4, WOOD_D)
    for i in range(4):
        y = 892 + i * 13
        cv.capsule(146, y, 124, y - 14, 5, (196, 150, 84))
        cv.capsule(146, y, 168, y - 14, 5, (196, 150, 84))


def smooth(pts, rounds=3):
    """Chaikin corner-cutting so hand-placed silhouettes read soft."""
    for _ in range(rounds):
        out = []
        for i in range(len(pts)):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % len(pts)]
            out.append((x0 * 0.75 + x1 * 0.25, y0 * 0.75 + y1 * 0.25))
            out.append((x0 * 0.25 + x1 * 0.75, y0 * 0.25 + y1 * 0.75))
        pts = out
    return pts


def leaf(cv, cx, cy, length, width, tilt, col):
    """A pointed scoring slash: two arcs meeting at the tips."""
    pts = []
    for i in range(13):
        t = i / 12
        along = (t - 0.5) * length
        across = math.sin(t * math.pi) * width
        pts.append((cx + along * math.cos(tilt) - across * math.sin(tilt),
                    cy + along * math.sin(tilt) + across * math.cos(tilt)))
    for i in range(11, -1, -1):
        t = i / 12
        along = (t - 0.5) * length
        across = -math.sin(t * math.pi) * width * 0.55
        pts.append((cx + along * math.cos(tilt) - across * math.sin(tilt),
                    cy + along * math.sin(tilt) + across * math.cos(tilt)))
    cv.poly(pts, col)


def loaf(cv):
    # Lopsided silhouette: proud tall dome on the left, the right
    # lobe slumped and drooping like it is melting off the lift.
    outline = smooth([
        (252, 438), (222, 348), (268, 248), (372, 172), (512, 148),
        (642, 182), (752, 262), (818, 372), (796, 486), (736, 548),
        (676, 508), (612, 462), (512, 478), (402, 472), (312, 462),
    ])
    cx = sum(p[0] for p in outline) / len(outline)
    cy = sum(p[1] for p in outline) / len(outline)
    cv.poly([(cx + (x - cx) * 1.025, cy + (y - cy) * 1.045) for x, y in outline],
            CRUST_D)
    cv.poly(outline, CRUST)
    # Golden light upper left, toasted shade on the droop + belly.
    cv.poly(smooth([(282, 330), (330, 220), (452, 172), (580, 190),
                    (520, 300), (400, 356), (310, 372)]), CRUST_L, 0.8)
    cv.poly(smooth([(640, 300), (752, 340), (790, 460), (736, 532),
                    (680, 492), (628, 440), (612, 356)]), (168, 98, 44), 0.65)
    # Fold crease where the drooping lobe bends over his hand.
    cv.arc(700, 430, 92, 118, -1.25, 0.75, 4, CRUST_D, 0.28)
    cv.poly(smooth([(300, 430), (512, 452), (700, 446), (640, 478),
                    (420, 480), (330, 462)]), (158, 90, 40), 0.5)
    # Toasted speckles and flour dusting on the crown.
    rng = Lcg(20261217)
    for _ in range(130):
        x = 270 + rng.next() * 500
        y = 185 + rng.next() * 250
        cv.ellipse(x, y, 3 + rng.next() * 7, 2 + rng.next() * 4,
                   (170, 102, 46), 0.35)
    for _ in range(70):
        a = rng.next() * math.pi
        r = 0.3 + 0.65 * rng.next()
        x = 460 + math.cos(a) * 235 * r
        y = 300 - math.sin(a) * 128 * r
        cv.ellipse(x, y, 4 + rng.next() * 11, 3 + rng.next() * 6, FLOUR, 0.45)
    # Scoring slashes opening to pale crumb, one on the droop.
    for sx, sy, tilt in ((352, 268, -0.42), (500, 228, -0.3), (648, 300, 0.38)):
        leaf(cv, sx, sy, 118, 21, tilt, CRUST_D)
        leaf(cv, sx, sy - 3, 104, 15, tilt, CRUMB)
    # Steam curls.
    for x, phase in ((340, 0.0), (512, 1.4), (672, 2.6)):
        for i in range(26):
            t = i / 25
            sx = x + math.sin(phase + t * 5.2) * 22 * t
            sy = 122 - t * 66
            cv.ellipse(sx, sy, 7 + t * 9, 7 + t * 9, WHITE, 0.34 * (1 - t * 0.6))


def mouse(cv):
    """The care act: a tiny mouse waits with a plate for slice one."""
    cv.ellipse(862, 944, 86, 18, (90, 52, 34), 0.4)
    cv.arc(918, 902, 52, 40, -0.4, 1.9, 7, PINK)          # tail
    cv.ellipse(862, 896, 52, 46, (150, 158, 172))          # body
    cv.ellipse(862, 908, 36, 30, (196, 202, 214))          # belly
    cv.ellipse(838, 842, 34, 32, (150, 158, 172))          # head
    cv.ellipse(812, 812, 20, 20, (150, 158, 172))          # ears
    cv.ellipse(856, 806, 20, 20, (150, 158, 172))
    cv.ellipse(812, 812, 11, 11, PINK)
    cv.ellipse(856, 806, 11, 11, PINK)
    cv.ellipse(826, 838, 7, 9, INK)                        # eye up
    cv.ellipse(824, 834, 3, 3, WHITE)
    cv.ellipse(806, 856, 8, 6, PINK)                       # nose
    for dy in (-6, 2):
        cv.capsule(806, 856 + dy, 776, 850 + dy * 2, 2, WHITE, 0.8)
    cv.capsule(846, 884, 806, 862, 11, (150, 158, 172))    # arm to plate
    cv.ellipse(782, 856, 52, 13, WHITE)                    # plate
    cv.ellipse(782, 852, 40, 9, (226, 236, 238))
    cv.ellipse(838, 940, 22, 10, PINK)                     # feet
    cv.ellipse(884, 940, 22, 10, PINK)


def robot(cv):
    # Ground shadow and flour skid marks.
    cv.ellipse(512, 942, 235, 34, (90, 52, 34), 0.45)
    cv.capsule(330, 928, 452, 916, 9, FLOUR, 0.75)
    cv.capsule(694, 928, 572, 916, 9, FLOUR, 0.75)
    # Legs buckling outward, coral shoes sliding apart.
    cv.capsule(472, 812, 428, 876, 27, MINT_D)
    cv.capsule(552, 812, 596, 876, 27, MINT_D)
    cv.capsule(428, 876, 392, 922, 24, MINT)
    cv.capsule(596, 876, 632, 922, 24, MINT)
    cv.ellipse(378, 934, 62, 25, CORAL_D)
    cv.ellipse(646, 934, 62, 25, CORAL_D)
    cv.ellipse(364, 924, 46, 17, CORAL)
    cv.ellipse(632, 924, 46, 17, CORAL)
    cv.capsule(336, 942, 420, 942, 4, CREAM)
    cv.capsule(604, 942, 688, 942, 4, CREAM)
    # Arms straining up to the loaf underside.
    cv.capsule(438, 700, 352, 560, 30, MINT_D)
    cv.capsule(586, 700, 672, 560, 30, MINT_D)
    cv.capsule(352, 560, 330, 452, 26, MINT)
    cv.capsule(672, 560, 694, 452, 26, MINT)
    cv.ellipse(330, 446, 34, 30, CREAM)
    cv.ellipse(694, 446, 34, 30, CREAM)
    for hx in (330, 694):
        for off in (-20, 0, 20):
            cv.capsule(hx + off, 448, hx + off, 420, 8, CREAM)
    # Tremble arcs beside the straining forearms.
    for cx, flip in ((288, -1), (736, 1)):
        for r in (30, 48):
            a0 = -0.9 if flip < 0 else math.pi - 0.9
            cv.arc(cx, 500, r, r, a0, a0 + 1.8, 5, GOLD, 0.9)
    # Body: mint tin, cream apron with coral pocket and heart.
    cv.rrect(420, 652, 184, 190, 62, MINT_D)
    cv.rrect(430, 642, 164, 190, 58, MINT)
    cv.poly([(462, 690), (562, 690), (588, 838), (436, 838)], WHITE)
    cv.capsule(462, 690, 512, 646, 9, WHITE)
    cv.capsule(562, 690, 512, 646, 9, WHITE)
    cv.ellipse(497, 728, 14, 13, CORAL)
    cv.ellipse(527, 728, 14, 13, CORAL)
    cv.poly([(485, 734), (539, 734), (512, 762)], CORAL)
    cv.capsule(466, 800, 558, 800, 4, (238, 226, 204))
    # Flour smears on the apron skirt, clear of the heart.
    rng = Lcg(777)
    for _ in range(18):
        cv.ellipse(456 + rng.next() * 112, 776 + rng.next() * 52,
                   4 + rng.next() * 9, 3 + rng.next() * 5, FLOUR, 0.75)
    # Head: round tin, side ears, antenna star.
    cv.ellipse(398, 576, 26, 34, CORAL)
    cv.ellipse(626, 576, 26, 34, CORAL)
    cv.ellipse(512, 574, 118, 108, MINT_D)
    cv.ellipse(512, 566, 112, 102, (222, 242, 228))
    cv.ellipse(468, 522, 62, 44, WHITE, 0.75)
    cv.capsule(512, 468, 512, 430, 7, MINT_D)
    cv.ellipse(512, 420, 17, 17, GOLD)
    cv.ellipse(506, 414, 6, 6, WHITE)
    # Tilted chef hat, flour-dusted, perched left.
    cv.ellipse(428, 482, 58, 40, (214, 224, 226))
    cv.ellipse(472, 466, 52, 42, (214, 224, 226))
    cv.ellipse(424, 474, 56, 38, WHITE)
    cv.ellipse(468, 458, 50, 40, WHITE)
    cv.capsule(390, 508, 502, 490, 14, (226, 232, 230))
    cv.capsule(390, 502, 502, 484, 11, WHITE)
    # Face beaming up: raised brows, eyes up, open proud grin.
    cv.arc(466, 548, 26, 16, math.pi * 1.08, math.pi * 1.92, 6, INK)
    cv.arc(558, 548, 26, 16, math.pi * 1.08, math.pi * 1.92, 6, INK)
    cv.ellipse(466, 578, 27, 31, WHITE)
    cv.ellipse(558, 578, 27, 31, WHITE)
    cv.ellipse(466, 562, 14, 17, INK)
    cv.ellipse(558, 562, 14, 17, INK)
    cv.ellipse(461, 554, 5, 6, WHITE)
    cv.ellipse(553, 554, 5, 6, WHITE)
    cv.ellipse(430, 616, 24, 14, PINK, 0.85)
    cv.ellipse(594, 616, 24, 14, PINK, 0.85)
    cv.arc(512, 606, 42, 34, math.pi * 0.12, math.pi * 0.88, 8, INK)
    cv.poly([(486, 632), (538, 632), (512, 656)], (150, 62, 62))
    # Flour dust on cheeks and chin.
    for x, y, r in ((448, 640, 13), (576, 642, 11), (512, 664, 9)):
        cv.ellipse(x, y, r, r * 0.6, FLOUR, 0.85)


def sparkles(cv):
    for x, y, r in ((196, 300, 20), (842, 262, 24), (876, 470, 16),
                    (150, 520, 15), (806, 646, 18), (222, 688, 14)):
        cv.poly([(x, y - r), (x + r * 0.28, y - r * 0.28), (x + r, y),
                 (x + r * 0.28, y + r * 0.28), (x, y + r),
                 (x - r * 0.28, y + r * 0.28), (x - r, y),
                 (x - r * 0.28, y - r * 0.28)], GOLD, 0.95)


def render():
    cv = Canvas()
    background(cv)
    chalkboard(cv)
    flour_sack(cv)
    loaf(cv)
    robot(cv)
    mouse(cv)
    sparkles(cv)
    # Box downsample SS x SS to the final 1024x1024.
    out = bytearray(W * W * 3)
    for y in range(W):
        for x in range(W):
            acc = [0, 0, 0]
            for dy in range(SS):
                base = ((y * SS + dy) * S + x * SS) * 3
                for dx in range(SS):
                    i = base + dx * 3
                    acc[0] += cv.px[i]
                    acc[1] += cv.px[i + 1]
                    acc[2] += cv.px[i + 2]
            j = (y * W + x) * 3
            out[j] = acc[0] // (SS * SS)
            out[j + 1] = acc[1] // (SS * SS)
            out[j + 2] = acc[2] // (SS * SS)
    return bytes(out)


def png_bytes(rgb):
    raw = bytearray()
    stride = W * 3
    for y in range(W):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", W, W, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    data = png_bytes(render())
    target = "/output/entry.png" if os.path.isdir("/output") else "entry.png"
    with open(target, "wb") as fh:
        fh.write(data)
    print(target, len(data))


if __name__ == "__main__":
    main()
