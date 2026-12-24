"""Portable, per-writer PDF handwriting renderer. See WORKFLOW.md for the data contract."""

import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import cv2 as cv
import numpy as np
import pymupdf as pdf
from PIL import Image, ImageDraw, ImageFont, ImageOps

from pdfink import apply, render
from pen import ASSETS, Pen, han
from segment import split_row


def save_json(dst, value):
    Path(dst).write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def picture(src):
    with Image.open(src) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


def preflight(path):
    with pdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("请先提供可读取的未加密 PDF")
        counts = Counter()
        for page in doc:
            if page.rotation:
                raise ValueError(f"第 {page.number + 1} 页有旋转，需先校正")
            text = page.get_text()
            if not text.strip():
                raise ValueError(
                    f"第 {page.number + 1} 页没有文字层，需先做 OCR 或重排"
                )
            counts.update(c for c in text if han(c))
        if not counts:
            raise ValueError("未找到可提取的汉字")
        return counts


def init(source, photos, folder):
    source = Path(source).resolve()
    folder = Path(folder).resolve()
    if folder.exists() and any(folder.iterdir()):
        raise ValueError("请为每位书写者指定新的空目录")
    counts = preflight(source)
    folder.mkdir(parents=True, exist_ok=True)
    cfg = {
        "pdf": os.path.relpath(source, folder)
        if source.drive == folder.drive
        else str(source),
        "seed": 42,
        "photos": [],
    }
    for i, item in enumerate(photos, 1):
        im = picture(item)
        im.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
        name = f"photo-{i:02d}.png"
        im.save(folder / name)
        cfg["photos"].append({"file": name, "size": list(im.size), "lines": []})
    save_json(folder / "job.json", cfg)
    save_json(folder / "frequency.json", counts.most_common())
    return folder / "job.json"


def cuts(job):
    path = Path(job).resolve()
    cfg = read_json(path)
    items = []
    for i, photo in enumerate(cfg["photos"], 1):
        im = cv.cvtColor(
            np.asarray(picture(path.parent / photo["file"])), cv.COLOR_RGB2BGR
        )
        h, w = im.shape[:2]
        if [w, h] != photo["size"]:
            raise ValueError("图片尺寸与标注不符")
        for j, line in enumerate(photo["lines"], 1):
            name = f"{i}.{j}"
            a, b, u, v = map(int, line["box"])
            if not (0 <= a < u <= w and 0 <= b < v <= h):
                raise ValueError("标注越界 " + name)
            text = line["text"]
            try:
                tiles = split_row(im[b:v, a:u], text)
            except Exception as err:
                raise ValueError(f"{name} {text} 切分失败，请重新标注。{err}") from err
            for k, c in enumerate(text, 1):
                items.append(
                    (
                        name + "." + str(k),
                        c,
                        tiles.get(k - 1),
                        k in line.get("skip", []),
                    )
                )
    if not items:
        raise ValueError("没有行标注。请先在 job.json 添加 lines 或运行 label。")
    return items


def proof(job):
    folder = Path(job).resolve().parent
    items = cuts(job)
    font = ImageFont.truetype(str(ASSETS / "LongCang-Regular.ttf"), 23)
    label = ImageFont.truetype(str(ASSETS / "Kalam-Regular.ttf"), 15)
    for first in range(0, len(items), 180):
        group = items[first : first + 180]
        page = Image.new("RGB", (960, 92 * ((len(group) + 11) // 12)), "white")
        d = ImageDraw.Draw(page)
        for n, (key, c, mat, skipped) in enumerate(group):
            x = n % 12 * 80
            y = n // 12 * 92
            d.rectangle(
                (x, y, x + 79, y + 91),
                fill=("#f6dad3" if skipped or mat is None else "white"),
                outline="#d7e0df",
            )
            if mat is not None:
                glyph = Image.fromarray(255 - mat)
                glyph.thumbnail((72, 43))
                page.paste(glyph, (x + (80 - glyph.width) // 2, y + 3))
            d.text((x + 40, y + 59), c, font=font, anchor="mm", fill="#8c351c")
            d.text((x + 40, y + 79), key, font=label, anchor="mm", fill="#184754")
        page.save(folder / f"proof-{first // 180 + 1:02d}.png")
    return items


def convert(job):
    job = Path(job).resolve()
    cfg = read_json(job)
    base = job.parent
    source = (base / cfg["pdf"]).resolve()
    counts = preflight(source)
    bank = defaultdict(list)
    saved = {}
    for key, c, mat, skip in proof(job):
        if mat is not None and not skip:
            bank[c].append(mat)
            saved[key + c] = mat
    if not sum(counts[c] for c in bank):
        raise ValueError("字库与 PDF 没有共同汉字，请参考 frequency.json 补充样本。")
    np.savez_compressed(base / "glyphs.npz", **saved)
    pen = Pen(dict(bank), seed=int(cfg.get("seed", 42)))
    out = base / "handwritten.pdf"
    tmp = base / "handwritten.part.pdf"
    if source in (out.resolve(), tmp.resolve()):
        raise ValueError("输出不得覆盖源文件")
    with pdf.open(source) as doc:
        texts = [p.get_text() for p in doc]
        toc = doc.get_toc()
        for p in doc:
            if p.rect.get_area() > 3500000:
                raise ValueError("页面尺寸过大，请先缩小")
            apply(p, render(p, pen, 4.0))
        doc.set_metadata(
            dict(doc.metadata, subject="由个人字形样本与字体合成的手写排版")
        )
        doc.save(tmp, garbage=3, deflate=True)
    with pdf.open(tmp) as doc:
        if doc.get_toc() != toc or [p.get_text() for p in doc] != texts:
            raise ValueError("搜索文字或书签校验失败，请检查临时文件。")
        if Counter(c for c in pen.used.elements() if han(c)) != counts:
            raise ValueError("汉字数量校验失败")
        doc[0].get_pixmap(matrix=pdf.Matrix(2, 2)).save(str(base / "preview.png"))
    os.replace(tmp, out)
    n = sum(counts.values())
    hit = pen.stats["photo"]
    report = {
        "pages": len(texts),
        "samples": len(saved),
        "sample_types": len(bank),
        "han": n,
        "from_photos": hit,
        "from_font": pen.stats["adapted"],
        "source_han": pen.stats["source_han"],
        "coverage_percent": round(100 * hit / n, 2),
        "fit_enabled": pen.handfit is not None,
        "text_checked": True,
        "missing": [[c, f] for c, f in counts.most_common() if c not in bank],
    }
    save_json(base / "report.json", report)
    print(f"{len(texts)} pages, {hit}/{n} photo glyphs, {out}")
    return report


def demo(folder):
    folder = Path(folder).resolve()
    if folder.exists() and any(folder.iterdir()):
        raise ValueError("请选择空的测试目录")
    folder.mkdir(parents=True, exist_ok=True)
    texts = ["山川湖海日月星辰", "春夏秋冬风雨雷电", "青山绿水白云蓝天"]
    font = ImageFont.truetype(str(ASSETS / "LongCang-Regular.ttf"), 70)
    im = Image.new("RGB", (850, 350), "#fffdfa")
    draw = ImageDraw.Draw(im)
    lines = []
    for i, text in enumerate(texts):
        y0 = 28 + 105 * i
        draw.line((10, y0 + 79, 840, y0 + 79), fill="#acb7bc", width=2)
        for j, c in enumerate(text):
            draw.text(
                (110 + j * 83, y0 + 40 + (j % 3) - 1),
                c,
                anchor="mm",
                fill="black",
                font=font,
            )
        lines.append({"box": [68, y0, 732, y0 + 84], "text": text, "skip": []})
    im.save(folder / "fixture.png")
    with pdf.open() as d:
        for text in [
            "青山绿水，春夏秋冬。",
            "山川湖海，日月星辰。",
            "风雨雷电，白云蓝天。",
        ]:
            p = d.new_page(width=420, height=290)
            p.draw_rect((21, 35, 399, 120), width=0.8, fill=(1, 1, 1))
            p.insert_text((40, 88), text + "测试", fontname="china-s", fontsize=24)
            p.insert_text((40, 155), "Demo 123 / ABC", fontsize=20)
        d.set_toc([[1, "Test", 1]])
        d.save(folder / "test.pdf")
    j = init(folder / "test.pdf", [folder / "fixture.png"], folder / "run")
    cfg = read_json(j)
    cfg["photos"][0]["lines"] = lines
    save_json(j, cfg)
    report = convert(j)
    assert (
        report["pages"] == 3
        and report["samples"] == 24
        and report["from_photos"] == 24
        and report["from_font"] == 6
    )
    with pdf.open(j.parent / "handwritten.pdf") as result:
        for p in result:
            pix = p.get_pixmap(clip=(35, 46, 390, 113), colorspace=pdf.csGRAY)
            assert np.sum(np.frombuffer(pix.samples, np.uint8) < 170) > 400
    print("Synthetic fixture checks passed. This is not real writer data.")


def main():
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest="action", required=True)
    p = sub.add_parser("init")
    p.add_argument("folder")
    p.add_argument("pdf")
    p.add_argument("photos", nargs="+")
    for name in ["label", "proof", "render"]:
        sub.add_parser(name).add_argument("job")
    sub.add_parser("demo").add_argument("folder")
    args = a.parse_args()
    if args.action == "demo":
        demo(args.folder)
    if args.action == "init":
        print(init(args.pdf, args.photos, args.folder))
    if args.action == "proof":
        print(len(proof(args.job)), "candidates")
    if args.action == "render":
        convert(args.job)
    if args.action == "label":
        from label import edit

        edit(Path(args.job).resolve())


if __name__ == "__main__":
    main()
