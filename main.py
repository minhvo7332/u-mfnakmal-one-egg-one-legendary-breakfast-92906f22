#!/usr/bin/env python3
"""One Egg, One Legendary Breakfast -- procedural breakfast-plate renderer.

The competition's program writes one image to /output/entry.png; a vision
judge compares entries two at a time on appetite, clever use of one egg,
the idea, and the craft of the shot.

There is no model gateway and no network in the grading sandbox, and the
entry may only run code it ships, so the photograph is rendered here in
pure Python stdlib: a warm wooden table, a linen napkin, a ceramic plate,
and one egg stretched into a full feast -- a golden frittata round with a
cloud-white ring and one big glossy yolk dome at its heart, toast
soldiers, roasted tomatoes, melting butter, herbs, paprika and steam.

Deterministic: every random choice comes from one seeded generator, so
two runs write byte-identical PNGs. Output is 1024x1024, under 1 MiB.
"""

import hashlib
import math
import os
import random
import struct
import zlib

W = H = 1024
OUT = "/output/entry.png"
SEED = 20261205

rng = random.Random(SEED)

# ---------------------------------------------------------------- canvas
buf = bytearray(W * H * 3)


def clamp(v, lo=0, hi=255):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c0, c1, t):
    return (int(lerp(c0[0], c1[0], t)),
            int(lerp(c0[1], c1[1], t)),
            int(lerp(c0[2], c1[2], t)))


def set_px(x, y, c):
    if 0 <= x < W and 0 <= y < H:
        i = (y * W + x) * 3
        buf[i] = c[0]
        buf[i + 1] = c[1]
        buf[i + 2] = c[2]


def blend_px(x, y, c, a):
    """Alpha-blend colour c (a in 0..1) onto the pixel."""
    if 0 <= x < W and 0 <= y < H:
        i = (y * W + x) * 3
        buf[i] = int(buf[i] + (c[0] - buf[i]) * a)
        buf[i + 1] = int(buf[i + 1] + (c[1] - buf[i + 1]) * a)
        buf[i + 2] = int(buf[i + 2] + (c[2] - buf[i + 2]) * a)


def hspan(y, x0, x1, c):
    """Fill row y over [x0, x1) with a solid colour (clipped)."""
    if y < 0 or y >= H:
        return
    x0 = max(0, int(x0))
    x1 = min(W, int(x1))
    if x1 <= x0:
        return
    i = (y * W + x0) * 3
    n = x1 - x0
    buf[i:i + n * 3] = bytes(c) * n


def ellipse(cx, cy, rx, ry, c):
    """Filled ellipse, solid colour."""
    rx = int(rx)
    ry = int(ry)
    if rx <= 0 or ry <= 0:
        return
    for y in range(max(0, cy - ry), min(H, cy + ry + 1)):
        dy = (y - cy) / ry
        dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
        hspan(y, cx - dx, cx + dx + 1, c)


def disc_grad(cx, cy, r, c_edge, c_mid, c_center, rings=26):
    """Filled disc shaded as concentric rings: edge -> mid -> centre."""
    for k in range(rings, 0, -1):
        t = k / rings  # 1 at the edge, ~0 at the centre
        if t > 0.5:
            col = mix(c_mid, c_edge, (t - 0.5) * 2.0)
        else:
            col = mix(c_center, c_mid, t * 2.0)
        ellipse(cx, cy, r * t, r * t, col)


def poly(points, c):
    """Filled polygon (scanline), solid colour."""
    if len(points) < 3:
        return
    ys = [p[1] for p in points]
    y0 = max(0, int(math.ceil(min(ys))))
    y1 = min(H - 1, int(math.floor(max(ys))))
    n = len(points)
    for y in range(y0, y1 + 1):
        xs = []
        for i in range(n):
            x0, y0p = points[i]
            x1, y1p = points[(i + 1) % n]
            if (y0p <= y < y1p) or (y1p <= y < y0p):
                t = (y - y0p) / (y1p - y0p)
                xs.append(x0 + (x1 - x0) * t)
        xs.sort()
        for j in range(0, len(xs) - 1, 2):
            hspan(y, xs[j], xs[j + 1] + 1, c)


def poly_vgrad(points, c_top, c_bot):
    """Filled polygon with a vertical gradient (top colour -> bottom)."""
    if len(points) < 3:
        return
    ys = [p[1] for p in points]
    y0 = max(0, int(math.ceil(min(ys))))
    y1 = min(H - 1, int(math.floor(max(ys))))
    ymin, ymax = min(ys), max(ys)
    n = len(points)
    for y in range(y0, y1 + 1):
        xs = []
        for i in range(n):
            x0, y0p = points[i]
            x1, y1p = points[(i + 1) % n]
            if (y0p <= y < y1p) or (y1p <= y < y0p):
                t = (y - y0p) / (y1p - y0p)
                xs.append(x0 + (x1 - x0) * t)
        xs.sort()
        if not xs:
            continue
        t = (y - ymin) / max(1.0, ymax - ymin)
        col = mix(c_top, c_bot, t)
        for j in range(0, len(xs) - 1, 2):
            hspan(y, xs[j], xs[j + 1] + 1, col)


def rrect(cx, cy, w, h, r, c):
    """Filled rounded rectangle (solid colour)."""
    x0, x1 = int(cx - w / 2), int(cx + w / 2)
    y0, y1 = int(cy - h / 2), int(cy + h / 2)
    for y in range(y0, y1 + 1):
        hspan(y, x0, x1 + 1, c)
    for (ex, ey) in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                     (x0 + r, y1 - r), (x1 - r, y1 - r)):
        ellipse(ex, ey, r, r, c)
    # square off the corners outside the rounded arcs
    for y in range(y0, y0 + r):
        hspan(y, x0 + r, x1 - r + 1, c)
    for y in range(y1 - r + 1, y1 + 1):
        hspan(y, x0 + r, x1 - r + 1, c)


def rot_rect(cx, cy, w, h, angle_deg, c):
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    pts = []
    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2),
                   (w / 2, h / 2), (-w / 2, h / 2)):
        pts.append((cx + dx * ca - dy * sa, cy + dx * sa + dy * ca))
    poly(pts, c)
    return pts


def thick_line(x0, y0, x1, y1, c, w):
    steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    for i in range(steps + 1):
        t = i / steps
        ellipse(int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t), w, w, c)


def arc(cx, cy, r, a0, a1, c, w, steps=60):
    for i in range(steps + 1):
        t = a0 + (a1 - a0) * i / steps
        ellipse(int(cx + r * math.cos(t)), int(cy + r * math.sin(t)), w, w, c)


def speckle(cx, cy, r, colours, count, rmin=1, rmax=3):
    """Scatter small dots of the given colours inside a disc."""
    for _ in range(count):
        a = rng.uniform(0, 2 * math.pi)
        d = r * math.sqrt(rng.random())
        x = int(cx + d * math.cos(a))
        y = int(cy + d * math.sin(a))
        col = colours[rng.randrange(len(colours))]
        ellipse(x, y, rng.randint(rmin, rmax), rng.randint(rmin, rmax), col)


# ---------------------------------------------------------------- table
def draw_table():
    top = (146, 94, 52)
    bot = (104, 64, 34)
    for y in range(H):
        t = y / (H - 1)
        hspan(y, 0, W, mix(top, bot, t))
    # plank seams
    for sy in (256, 512, 768):
        for x in range(0, W, 7):
            hspan(sy, x, x + 7, (58, 34, 18))
        hspan(sy + 1, 0, W, (140, 92, 50))
    # wood grain: short faint streaks
    for _ in range(170):
        y = rng.randrange(H)
        x = rng.randrange(W - 200)
        ln = rng.randrange(40, 220)
        tone = rng.random()
        if tone < 0.5:
            col = (122, 78, 42)
        else:
            col = (168, 112, 62)
        hspan(y, x, x + ln, col)
    # soft frame darkening at the edges
    for k in range(48):
        t = k / 48
        col = mix((70, 42, 22), (146, 94, 52), t)
        hspan(k, 0, W, col)
        hspan(H - 1 - k, 0, W, col)


# ---------------------------------------------------------------- napkin
def draw_napkin():
    pts = rot_rect(300, 700, 560, 560, -14, (242, 231, 205))
    # folded corner: a slightly darker triangle at the top right
    poly([(560, 430), (640, 470), (520, 560)], (226, 211, 174))
    _ = pts


# ---------------------------------------------------------------- plate
PLATE_CX, PLATE_CY, PLATE_R = 512, 575, 335


def draw_plate():
    # soft shadow under the plate
    ellipse(PLATE_CX + 16, PLATE_CY + 22, PLATE_R + 6, PLATE_R - 8, (74, 44, 22))
    ellipse(PLATE_CX + 10, PLATE_CY + 14, PLATE_R + 2, PLATE_R - 12, (88, 54, 28))
    # rim and well as concentric rings
    disc_grad(PLATE_CX, PLATE_CY, PLATE_R, (232, 222, 200),
              (250, 244, 228), (247, 240, 220), rings=30)
    disc_grad(PLATE_CX, PLATE_CY, PLATE_R - 42, (214, 200, 172),
              (238, 228, 204), (243, 234, 212), rings=18)
    # rim highlight arc, upper left (morning light)
    arc(PLATE_CX, PLATE_CY, PLATE_R - 18, math.radians(150),
        math.radians(250), (255, 252, 244), 5)
    # faint gold pinstripe on the rim
    arc(PLATE_CX, PLATE_CY, PLATE_R - 40, 0, 2 * math.pi, (198, 164, 96), 2)


# ---------------------------------------------------------------- food
def draw_frittata():
    cx, cy, r = PLATE_CX, PLATE_CY + 6, 262
    pts = []
    for k in range(72):
        a = 2 * math.pi * k / 72
        rr = r * (1 + 0.022 * math.sin(3 * a + 1.7)
                  + 0.016 * math.sin(7 * a + 0.4))
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    poly_vgrad(pts, (240, 189, 78), (206, 138, 38))
    # browned spots and golden bubbles
    speckle(cx, cy, r - 12, [(168, 102, 31), (138, 77, 22),
                             (190, 128, 44), (214, 158, 62)], 260, 1, 4)
    speckle(cx, cy, r - 12, [(246, 205, 110), (250, 220, 140)], 120, 1, 3)
    # soft gloss arc, upper left
    arc(cx - 30, cy - 20, 190, math.radians(140), math.radians(235),
        (252, 224, 150), 7)


def draw_yolk():
    cx, cy, r = PLATE_CX, PLATE_CY - 8, 128
    # per-pixel radial dome: deep orange edge -> gold -> bright centre
    for y in range(cy - r, cy + r + 1):
        for x in range(cx - r, cx + r + 1):
            dx, dy = x - cx, y - cy
            d = math.sqrt(dx * dx + dy * dy) / r
            if d > 1.0:
                continue
            t = d ** 1.4
            if t > 0.55:
                col = mix((245, 158, 11), (224, 123, 0), (t - 0.55) / 0.45)
            else:
                col = mix((255, 194, 28), (245, 158, 11), t / 0.55)
            # directional light from the upper left
            li = max(0.0, (-dx - dy) / (r * 1.4))
            col = (clamp(int(col[0] + 26 * li)),
                   clamp(int(col[1] + 20 * li)),
                   clamp(int(col[2] + 6 * li)))
            set_px(x, y, col)
    # runny smear escaping down-right: flat, so it reads as one yolk
    # breaking, never as a second yolk
    ellipse(cx + 112, cy + 88, 54, 20, (245, 158, 11))
    ellipse(cx + 112, cy + 86, 38, 12, (255, 194, 28))
    ellipse(cx + 100, cy + 80, 14, 5, (255, 224, 110))
    # specular highlight
    for y in range(cy - 88, cy - 8):
        for x in range(cx - 92, cx - 8):
            dx = (x - (cx - 52)) / 46.0
            dy = (y - (cy - 52)) / 30.0
            d = dx * dx + dy * dy
            if d < 1.0:
                blend_px(x, y, (255, 246, 192), 0.75 * (1 - d))


def draw_egg_white():
    cx, cy = PLATE_CX, PLATE_CY - 8
    # one flat cloud-white bed under the yolk, with a scalloped edge so it
    # reads as a single puffy white, not separate balls
    disc_grad(cx, cy, 184, (250, 242, 224), (252, 246, 232),
              (255, 250, 240), rings=14)
    for k in range(12):
        a = 2 * math.pi * k / 12 + 0.26
        x = int(cx + 178 * math.cos(a))
        y = int(cy + 178 * math.sin(a))
        ellipse(x, y, 24, 24, (250, 242, 224))
    # a few toasted golden tips on the scallops
    for k in (0, 3, 5, 8, 10):
        a = 2 * math.pi * k / 12 + 0.26
        x = int(cx + 178 * math.cos(a))
        y = int(cy + 178 * math.sin(a)) - 14
        ellipse(x, y, 17, 8, (217, 160, 91))


def draw_toast():
    # two golden toast soldiers leaning on the plate's right edge
    for (cx, cy, ang) in ((758, 618, 26), (716, 692, 16)):
        pts = rot_rect(cx, cy, 92, 190, ang, (156, 90, 30))
        inner = rot_rect(cx, cy, 74, 172, ang, (233, 185, 106))
        _ = (pts, inner)
        # crumb dots on the toast face
        for _ in range(26):
            a = math.radians(ang)
            lx = rng.uniform(-30, 30)
            ly = rng.uniform(-72, 72)
            x = int(cx + lx * math.cos(a) - ly * math.sin(a))
            y = int(cy + lx * math.sin(a) + ly * math.cos(a))
            ellipse(x, y, 2, 2, (214, 164, 84))


def draw_tomato(cx, cy, r):
    for y in range(cy - r, cy + r + 1):
        for x in range(cx - r, cx + r + 1):
            dx, dy = x - cx, y - cy
            d = math.sqrt(dx * dx + dy * dy) / r
            if d > 1.0:
                continue
            if d > 0.6:
                col = mix((232, 69, 47), (184, 31, 38), (d - 0.6) / 0.4)
            else:
                col = mix((255, 122, 82), (232, 69, 47), d / 0.6)
            set_px(x, y, col)
    # segments and seeds
    for k in range(5):
        a = 2 * math.pi * k / 5 + 0.6
        thick_line(cx, cy, int(cx + (r - 8) * math.cos(a)),
                   int(cy + (r - 8) * math.sin(a)), (214, 52, 44), 2)
    for k in range(5):
        a = 2 * math.pi * k / 5 + 0.6 + 0.6
        x = int(cx + (r * 0.55) * math.cos(a))
        y = int(cy + (r * 0.55) * math.sin(a))
        ellipse(x, y, 7, 4, (246, 216, 160))
    # gloss
    ellipse(cx - int(r * 0.35), cy - int(r * 0.4), 14, 8, (255, 190, 170))


def draw_butter():
    cx, cy = PLATE_CX - 150, PLATE_CY - 128
    rot_rect(cx, cy, 58, 44, -18, (250, 214, 77))
    rot_rect(cx, cy, 44, 32, -18, (255, 228, 120))
    ellipse(cx - 8, cy - 6, 10, 5, (255, 246, 180))
    # a melting drip
    ellipse(cx + 22, cy + 26, 12, 7, (250, 214, 77))


def draw_herbs():
    # scattered basil leaves on the frittata
    for _ in range(12):
        a = rng.uniform(0, 2 * math.pi)
        d = rng.uniform(150, 235)
        x = int(PLATE_CX + d * math.cos(a))
        y = int(PLATE_CY + 6 + d * math.sin(a) * 0.9)
        ang = rng.uniform(0, 180)
        rot_rect(x, y, 26, 12, ang, (47, 125, 50))
        rot_rect(x, y, 18, 7, ang, (76, 175, 80))
    # chive dashes
    for _ in range(26):
        a = rng.uniform(0, 2 * math.pi)
        d = rng.uniform(60, 250)
        x = int(PLATE_CX + d * math.cos(a))
        y = int(PLATE_CY + 6 + d * math.sin(a) * 0.9)
        rot_rect(x, y, 12, 3, rng.uniform(0, 180), (56, 142, 60))
    # paprika dust and salt flakes over the egg
    speckle(PLATE_CX, PLATE_CY - 8, 200, [(178, 62, 32), (196, 84, 40)],
            130, 1, 2)
    speckle(PLATE_CX, PLATE_CY - 8, 220, [(255, 250, 240)], 70, 1, 2)


def draw_steam():
    for base_x, phase in ((452, 0.0), (512, 1.9), (572, 3.6)):
        for step in range(16):
            t = step / 15
            y = int(430 - t * 210)
            x = int(base_x + 20 * math.sin(t * 5.0 + phase) + 6 * t)
            r = int(12 + 12 * t)
            alpha = 0.10 * (1 - t * 0.55)
            for yy in range(y - r, y + r + 1):
                for xx in range(x - r, x + r + 1):
                    dx, dy = xx - x, yy - y
                    if dx * dx + dy * dy <= r * r:
                        blend_px(xx, yy, (255, 250, 240), alpha)


# ---------------------------------------------------------------- cutlery
def draw_cutlery():
    # fork, left of the plate
    for y in range(330, 820):
        hspan(y, 94, 124, (178, 184, 190))
    hspan(330, 94, 124, (210, 215, 220))
    for y in range(330, 820):
        hspan(y, 96, 100, (225, 230, 235))
    for k in range(4):
        x0 = 90 + k * 10
        for y in range(268, 336):
            hspan(y, x0, x0 + 7, (178, 184, 190))
    ellipse(109, 330, 18, 10, (178, 184, 190))
    # knife, right of the plate
    poly([(908, 300), (928, 300), (934, 560), (922, 560)], (196, 202, 208))
    poly([(910, 302), (924, 302), (928, 556), (920, 556)], (228, 233, 238))
    for y in range(560, 830):
        hspan(y, 906, 934, (92, 58, 32))
    for y in range(560, 830):
        hspan(y, 908, 911, (120, 80, 46))


# ---------------------------------------------------------------- caption
FONT = {
    'A': (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    'B': ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    'D': ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
    'E': ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    'F': ("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    'G': (".####", "#....", "#....", "#.###", "#...#", "#...#", ".###."),
    'K': ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    'L': ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    'N': ("#...#", "##..#", "##..#", "#.#.#", "#..##", "#..##", "#...#"),
    'O': (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    'R': ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    'S': (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    'T': ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    'Y': ("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
    ' ': (".....", ".....", ".....", ".....", ".....", ".....", "....."),
    '.': (".....", ".....", ".....", ".....", ".....", "..#..", "..#.."),
}

CAPTION = "ONE EGG . ONE LEGENDARY BREAKFAST"


def draw_caption():
    scale = 3
    cw = 5 * scale + 3
    total = len(CAPTION) * cw - 3
    x0 = (W - total) // 2
    y0 = 984
    for ci, ch in enumerate(CAPTION):
        glyph = FONT.get(ch)
        if glyph is None:
            continue
        gx = x0 + ci * cw
        for row in range(7):
            for col in range(5):
                if glyph[row][col] == '#':
                    for dy in range(scale):
                        for dx in range(scale):
                            set_px(gx + col * scale + dx + 1,
                                   y0 + row * scale + dy + 2, (58, 36, 18))
                            set_px(gx + col * scale + dx,
                                   y0 + row * scale + dy, (248, 236, 210))


# ---------------------------------------------------------------- png
def write_png(path):
    raw = bytearray()
    for y in range(H):
        raw.append(0)  # filter: none
        raw += buf[y * W * 3:(y + 1) * W * 3]
    comp = zlib.compress(bytes(raw), 6)

    def chunk(tag, data):
        out = struct.pack(">I", len(data)) + tag + data
        out += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return out

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", comp)
    png += chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    os.chmod(path, 0o644)
    return len(png)


def main():
    draw_table()
    draw_napkin()
    draw_plate()
    draw_frittata()
    draw_egg_white()
    draw_yolk()
    draw_toast()
    draw_tomato(392, 700, 56)
    draw_tomato(612, 742, 50)
    draw_butter()
    draw_herbs()
    draw_steam()
    draw_cutlery()
    draw_caption()
    size = write_png(OUT)
    digest = hashlib.sha256(open(OUT, "rb").read()).hexdigest()
    print(f"wrote {OUT} 1024x1024 {size} bytes sha256={digest}")


if __name__ == "__main__":
    main()
