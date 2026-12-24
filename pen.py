"""Render verified pen samples and fit fallback dimensions to paired handwriting examples."""

import math
import random
from collections import Counter
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


def han(c):
    return "\u3400" <= c <= "\u9fff" or "\uf900" <= c <= "\ufaff"


def clamp(x, a, b):
    return min(b, max(a, x))


class Typeface:
    def __init__(self, path):
        self.path = str(path)
        self.font = ImageFont.truetype(self.path, 96)
        self.raster = lru_cache(maxsize=5000)(self.raster)
        with TTFont(self.path, lazy=True, fontNumber=0) as t:
            self.chars = set(t.getBestCmap())

    def raster(self, c):
        x, y, w, h = self.font.getbbox(c, anchor="ls")
        out = Image.new("L", (w - x + 4, h - y + 4))
        ImageDraw.Draw(out).text(
            (2 - x, 2 - y), c, anchor="ls", fill=255, font=self.font
        )
        box = out.getbbox()
        if box is None:
            raise ValueError("Empty glyph " + repr(c))
        return np.asarray(out.crop(box)).copy(), (y - 2 + (box[1] + box[3]) / 2) / 96


def features(im):
    h, w = im.shape
    m = im > 110
    return [
        1.0,
        w / 80 - 1,
        h / 80 - 1,
        float(m.mean()) - 0.2,
        float(np.std(m.mean(0))),
        float(np.std(m.mean(1))),
    ]


def fit(library, font):
    X = []
    Y = []
    for c, variants in library.items():
        if not han(c) or ord(c) not in font.chars:
            continue
        a = font.raster(c)[0]
        for v in variants:
            h, w = v.shape
            if h < 15 or w < 9 or h > 46 or w > 42:
                continue
            X.append(features(a))
            Y.append([w, h, (v > 110).mean()])
    if len(X) < 15:
        return None, None, None
    x = np.asarray(X)
    y = np.array(Y)
    reg = np.diag([0.005, 2, 2, 2, 5, 5])
    weights = np.linalg.solve(x.T @ x + reg, x.T @ y)
    residuals = y - x @ weights
    return weights, np.cov(residuals[:, :2].T), np.median(y, axis=0)


@lru_cache(maxsize=100)
def mesh(side):
    y, x = np.indices((side, side), dtype=np.float32)
    return x - side / 2, y - side / 2


class Pen:
    def __init__(self, bank, seed=42):
        self.bank = bank
        # Cache only for this render so a long-running window can release old writers.
        self.predict = lru_cache(maxsize=5000)(self.predict)
        self.cn = Typeface(ASSETS / "LongCang-Regular.ttf")
        self.en = Typeface(ASSETS / "Kalam-Regular.ttf")
        self.handfit, self.cov, self.size = fit(self.bank, self.cn)
        self.rand = random.Random(seed)
        self.rng = np.random.default_rng(seed)
        self.stats = Counter()
        self.used = Counter()
        self.last = {}
        self.fallback = Counter()

    def typeglyph(self, c):
        fonts = (self.cn,) if han(c) else (self.en, self.cn)
        for f in fonts:
            if ord(c) in f.chars:
                im, cy = f.raster(c)
                return im, cy
        raise ValueError("Unsupported character " + repr(c) + f" U+{ord(c):04X}")

    def predict(self, c):
        tile = self.typeglyph(c)[0]
        if self.handfit is None:
            return (
                tile,
                clamp(tile.shape[1] / 99.0, 0.34, 0.94),
                clamp(tile.shape[0] / 80.0, 0.16, 1.20),
            )
        pred = np.array(features(tile)) @ self.handfit
        h, w = tile.shape
        # Blend the paired fit with structural constraints, particularly for simple radicals.
        if c in "一二三十七八人入工土上口日小了":
            return tile, 0.8 * w / 81, 1.02 * h / 81
        return (
            tile,
            clamp(0.76 * pred[0] / 30 + 0.24 * w / 103, 0.43, 0.95),
            clamp(0.77 * pred[1] / 30 + 0.23 * h / 80, 0.62, 1.24),
        )

    def take(self, c):
        group = self.bank[c]
        n = len(group)
        pos = self.rand.randrange(n)
        if n > 1 and self.last.get(c) == pos:
            pos = (pos + 1) % n
        self.last[c] = pos
        return group[pos]

    def mark(self, canvas, c, x, y, em, cell, weight=False, compact=False):
        if c.isspace():
            return
        g = self.rand.gauss
        scale = 0.65 if compact else 1.0
        self.used[c] += 1
        ishan = han(c)
        ink = 0.0
        if c == "|":
            a = np.zeros((84, 16), np.uint8)
            a[2:-2, 5:11] = 255
            w, h = 0.115 * em, 0.93 * em
            angle = 0
            slant = 0
            warp = 0.003
            self.stats["other"] += 1
        elif ishan:
            sample = c in self.bank
            if sample:
                a = self.take(c)
                h, w = a.shape
                # Keep the original aspect and temper extremely tall / wide outliers.
                hh = clamp(1 + 0.56 * (h / 30 - 1), 0.70, 1.27)
                ww = clamp(0.80 + 0.58 * (w / 30 - 0.8), 0.43, 1.025)
                if c in "一二三":
                    ww = {"一": 0.75, "二": 0.70, "三": 0.76}[c]
                    hh = {"一": 0.104, "二": 0.39, "三": 0.56}[c]
                self.stats["photo"] += 1
                ink = 0.006
            else:
                a, ww, hh = self.predict(c)
                self.stats["adapted"] += 1
                self.fallback[c] += 1
                ink = 0.153
            wide = g(0, 0.06) * scale
            ww = ww * (1 + wide + g(0, 0.04) * scale)
            hh = hh * (1 + wide + g(0, 0.071 if not sample else 0.048) * scale)
            w = min(ww * em, cell * 1.035)
            h = min(hh * em, em * 1.32)
            x += g(0, 0.035) * em * scale
            y += g(0, 0.058) * em * scale
            angle = g(-1.0, 4.2 if not sample else 3.5) * scale
            slant = g(0.035 if not sample else 0, 0.072) * scale
            warp = 0.022 if not sample else 0.014
        elif c in "，。、":
            self.stats["other"] += 1
            arr = np.zeros((36, 32), np.uint8)
            if c == "。":
                cv.ellipse(
                    arr, (15, 17), (10, 10), g(0, 10), 0, 354, 255, 7, cv.LINE_AA
                )
                w, h = 0.15 * em, 0.156 * em
            else:
                line = (
                    [(10, 3), (15, 11), (19, 19), (16, 24), (12, 30)]
                    if c == "，"
                    else [(6, 6), (13, 16), (25, 25)]
                )
                cv.polylines(arr, [np.array(line, np.int32)], False, 255, 8, cv.LINE_AA)
                w, h = (0.205 * em, 0.27 * em) if c == "，" else (0.195 * em, 0.19 * em)
            a = arr
            x -= 0.28 * cell
            y += g(0.345, 0.035) * em
            angle = g(0, 11)
            slant = 0
            warp = 0.022
        else:
            self.stats["other"] += 1
            a, cy = self.typeglyph(c)
            ah, aw = a.shape
            islatin = c.isascii() and c.isalnum()
            fac = 1.1 if islatin else 1.0
            w = min(aw * fac / 96 * em, cell * 0.97)
            h = ah * fac / 96 * em
            if c in "Ⅰ①②③Σ→≤≥∶÷×−＝＋－=+-|<>“”〔〕":
                dy = 0
            elif c in "，。":
                dy = 0.36
            elif c in "（）()[]":
                dy = 0
            else:
                dy = clamp(0.38 + cy * fac, -0.39, 0.45)
            if c in "“”":
                dy = -0.32
            if c == "→":
                h = max(0.33 * em, h)
            if c in "il1I|":
                w = min(w, 0.28 * em)
            if c in "01" and cell > 0.51 * em:
                w *= 0.9
            x += g(0, 0.012) * em * scale
            y += (dy + g(0, 0.03) * scale) * em
            angle = 0 if c == "|" else g(-1, 2.8) * scale
            slant = g(-0.10, 0.049) if islatin else 0
            warp = 0.012
        w, h = float(w), float(h)
        if compact:
            h *= 0.92
        # One resampling pass, including small non-rigid pen movement.
        side = math.ceil(max(w, h) * 1.48 + 6)
        ox = round(x - side / 2)
        oy = round(y - side / 2)
        px, py = mesh(side)
        rad = angle * 0.017453293
        xx = (px + (slant - rad) * py) / max(2, w)
        yy = (py + rad * px) / max(2, h)
        if side > 12:
            disp = cv.resize(
                self.rng.normal(0, warp * scale, (4, 4, 2)).astype("f"),
                (side, side),
                interpolation=cv.INTER_CUBIC,
            )
            xx += disp[:, :, 0]
            yy += disp[:, :, 1]
        rows, cols = a.shape
        # A two-pixel fade protects the ends of strokes that meet a clipped tile edge.
        tile = cv.remap(
            a, (xx + 0.5) * cols - 0.5, (yy + 0.5) * rows - 0.5, cv.INTER_CUBIC
        )
        density = clamp(g(0.94 if not weight else 0.985, 0.045), 0.82, 1)
        if ishan:
            thickness = (0.074 if weight else 0) + ink + g(0, 0.020)
            if thickness > 0:
                tile = cv.addWeighted(
                    tile, 1 - thickness * 1.9, cv.dilate(tile, None), thickness * 1.9, 0
                )
            tile = cv.subtract(cv.convertScaleAbs(tile, alpha=1.19, beta=0), 5)
        patch = (255 - tile.astype("f") * density).astype(np.uint8)
        x0 = max(ox, 0)
        y0 = max(oy, 0)
        x1 = min(ox + side, canvas.shape[1])
        y1 = min(oy + side, canvas.shape[0])
        if x1 <= x0 or y1 <= y0:
            raise ValueError(f"Character outside page: {c}")
        dst = canvas[y0:y1, x0:x1]
        np.minimum(dst, patch[y0 - oy : y1 - oy, x0 - ox : x1 - ox], out=dst)

    def summary(self):
        p = self.stats["photo"]
        a = self.stats["adapted"]
        return dict(self.stats) | {
            "sample_types": len(self.bank),
            "samples": sum(map(len, self.bank.values())),
            "han": p + a,
            "photo_percent": round(p * 100 / max(1, p + a), 2),
            "distinct_han": sum(map(han, self.used)),
            "missing_by_frequency": self.fallback.most_common(),
        }
