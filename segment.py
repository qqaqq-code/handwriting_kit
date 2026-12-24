"""Segment transcribed horizontal runs from any single writer. No recognition backend."""

import cv2 as cv
import numpy as np

from pen import han


def split(im, labels):
    n = im.shape[1]
    widths = np.array([0.52 if c == "." else 1 for c in labels])
    step = n / widths.sum()
    proj = im.sum(axis=0)
    total = np.r_[0.0, np.cumsum(proj)]
    # Penalize dividing connected strokes, then glyph widths and empty cells.
    cut = np.convolve(proj, [0.17, 0.5, 0.5, 0.17], mode="full")[1 : n + 2]
    cut[0] = cut[n] = 0
    v = np.full(n + 1, 1.0e8)
    v[0] = 0
    back = []
    for c, f in zip(labels, widths):
        ds = np.arange(max(4, int(0.4 * f * step)), int(1.72 * f * step) + 1)
        j = np.arange(n + 1)[:, None] - ds
        safe = np.maximum(j, 0)
        diff = total[:, None] - total[safe]
        mat = np.where(j >= 0, v[safe], 1.0e8) + ((ds - step * f) / (0.25 * step)) ** 2
        if c == ".":
            mat += np.maximum(0, (diff - 40) / 11.0)
        elif c != "_":
            mat += np.clip((50 - diff) / 7.0, 0, 8)
        ix = np.argmin(mat, axis=1)
        back.append(ds[ix])
        v = mat[np.arange(n + 1), ix] + 1.6 * cut
    pos = [n]
    for d in reversed(back):
        pos.append(pos[-1] - d[pos[-1]])
    assert pos[-1] == 0
    return list(reversed(pos))


def isolate(tile):
    h, w = tile.shape
    _, idx, stats, centers = cv.connectedComponentsWithStats(
        (tile > 0.20).astype("uint8")
    )
    keep = np.zeros(len(stats), np.uint8)
    for k, (x, y, b, a, n) in enumerate(stats[1:], 1):
        if n < 3:
            continue
        if abs(centers[k][1] - h * 0.5) > h * 0.386 and a < h * 0.32:
            continue
        if (x == 0 or x + b == w) and b <= 2 and n < 13:
            continue
        if a < 3 and b > 15 and n / b < 1.5:
            continue
        keep[k] = 1
    mask = cv.dilate(keep[idx], np.ones((3, 3), np.uint8))
    m = (255 * tile * mask).astype("uint8")
    x, y, w, h = cv.boundingRect((m > 32).astype("uint8"))
    return m[y : y + h, x : x + w]


def split_row(box, label):
    if not label or not all(han(c) for c in label):
        raise ValueError("请只选择汉字，不含标点和英文。")
    gray = cv.cvtColor(box, cv.COLOR_BGR2GRAY)
    ratio = 42 / gray.shape[0]
    if not 0.38 < ratio * gray.shape[1] / (len(label) * 42) < 1.75:
        raise ValueError("所选区域与字数不符，请紧贴单行文字框选。")
    gray = cv.resize(gray, None, fx=ratio, fy=ratio, interpolation=cv.INTER_AREA)
    bg = cv.dilate(cv.GaussianBlur(gray, (5, 5), 0), np.ones((23, 23), np.uint8))
    alpha = np.maximum(0, 1 - gray / np.maximum(1, bg)).astype("f")
    if alpha.shape[1] > 54:
        bands = cv.morphologyEx(
            cv.dilate(alpha, np.ones((3, 1), np.uint8)),
            cv.MORPH_OPEN,
            np.ones((1, 47), np.uint8),
        )
        alpha -= bands * 0.75 * np.minimum(1, cv.blur(alpha, (39, 1)) * 2.7)
    alpha = np.clip((alpha - 0.22) / 0.61, 0.0, 1.0)
    edges = split(alpha, label)
    result = {}
    for j, (c, x, x1) in enumerate(zip(label, edges, edges[1:])):
        t = isolate(alpha[:, x:x1])
        if t.size and t.sum() > 5000:
            result[j] = t
    return result
