"""Render horizontal, selectable PDFs without rasterizing existing vector drawings."""

import math
import re

import cv2 as cv
import numpy as np
import pymupdf as pdf

from pen import han


def encode(canvas):
    ok, img = cv.imencode(".jpg", canvas, [cv.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError("JPEG encoding failed")
    return img.tobytes()


def spans(page):
    for b in page.get_text(
        "rawdict", flags=pdf.TEXTFLAGS_RAWDICT & ~pdf.TEXT_PRESERVE_IMAGES
    )["blocks"]:
        for line in b.get("lines", []):
            if abs(line["dir"][1]) > 0.01:
                raise ValueError("只支持横排文本。")
            yield from line["spans"]


def rawtext(span):
    return "".join(ch["c"] for ch in span["chars"])


def render(page, pen, zoom):
    if page.rotation:
        raise ValueError("请先将页面设为正向。")
    h, w = page.rect.height, page.rect.width
    canvas = np.full((math.ceil(h * zoom), math.ceil(w * zoom)), 255, "uint8")
    rand = pen.rand
    phase = rand.uniform(-3, 3)
    cnt = 0
    original = None
    for s in spans(page):
        if not rawtext(s).strip():
            continue
        size = s["size"]
        weight = "Bold" in s["font"]
        small = size < 10
        dy = rand.gauss(0, 0.023 * size)
        for ch in s["chars"]:
            c = ch["c"]
            if c.isspace():
                continue
            x0, y0, x1, y1 = ch["bbox"]
            x = (x0 + x1) / 2
            y = (y0 + y1) / 2 + dy
            y += size * (
                0.044 * math.sin(phase + x * 0.034 + y * 0.63)
                + 0.020 * math.cos(0.117 * x + 0.08 * y)
            )
            em = size * (1.065 if weight else 1.0)
            if han(c) and x1 - x0 < size * 0.78:
                em = min(em, (x1 - x0) * 1.3)
            if (
                c not in pen.bank
                and c not in "，。、|"
                and ord(c) not in pen.cn.chars
                and (han(c) or ord(c) not in pen.en.chars)
            ):
                # Preserve source-only symbols instead of silently dropping or inventing them.
                if original is None:
                    pm = page.get_pixmap(
                        matrix=pdf.Matrix(zoom, zoom),
                        colorspace=pdf.csGRAY,
                        alpha=False,
                    )
                    original = np.frombuffer(pm.samples, np.uint8).reshape(
                        pm.height, pm.width
                    )
                tx = slice(max(0, math.floor(x0 * zoom)), math.ceil(x1 * zoom))
                ty = slice(max(0, math.floor(y0 * zoom)), math.ceil(y1 * zoom))
                dst = canvas[ty, tx]
                np.minimum(dst, original[ty, tx], out=dst)
                pen.used[c] += 1
                pen.stats["source_symbols"] += 1
                if han(c):
                    pen.stats["source_han"] += 1
            else:
                pen.mark(
                    canvas,
                    c,
                    x * zoom,
                    y * zoom,
                    em * zoom,
                    max(0.16 * size, x1 - x0) * zoom,
                    weight,
                    small,
                )
            cnt += 1
    if not cnt:
        raise ValueError(f"第 {page.number + 1} 页没有可选择的文本，请先 OCR。")
    return canvas


def apply(page, canvas):
    doc = page.parent
    # Original text remains fully selectable. Force text objects to use invisible mode.
    page.clean_contents()
    ref = page.get_contents()[0]
    stream = doc.xref_stream(ref)
    if re.search(rb"\b[0-7] Tr\b", stream):
        raise ValueError("该 PDF 已含特殊文字图层。请先导出普通横排文字 PDF。")
    stream = b"BT 3 Tr ET\n" + stream
    doc.update_stream(ref, stream)
    # The pen layer must sit above white diagram labels and below no other ink.
    page.insert_image(
        page.rect, stream=encode(canvas), overlay=True, keep_proportion=False
    )
    ink = page.get_contents()[-1]
    doc.xref_set_key(
        page.xref, "Resources/ExtGState/PenMultiply", "<</BM/Multiply/Type/ExtGState>>"
    )
    doc.update_stream(ink, b"q /PenMultiply gs\n" + doc.xref_stream(ink) + b"\nQ")
