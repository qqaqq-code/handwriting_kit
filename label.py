"""Optional Tk interface for making and reviewing horizontal line annotations."""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import cv2 as cv
import numpy as np
from PIL import Image, ImageTk

from handwriting import convert, init, picture, read_json, save_json
from segment import split_row


def choose():
    root = tk.Tk()
    root.withdraw()
    try:
        pdf = filedialog.askopenfilename(
            title="选择文字 PDF", filetypes=[("PDF", "*.pdf")]
        )
        if not pdf:
            return
        photos = filedialog.askopenfilenames(
            title="选择同一人的手写照片",
            filetypes=[("图片", "*.jpg *.jpeg *.png *.webp *.bmp *.JPG *.JPEG *.PNG")],
        )
        if not photos:
            return
        folder = filedialog.askdirectory(
            title="选择一个新建的空文件夹，保存本次数据和输出"
        )
        if not folder:
            return
        job = init(pdf, photos, folder)
    except (OSError, ValueError, RuntimeError, cv.error, KeyError, AssertionError) as e:
        messagebox.showerror("无法创建任务", str(e))
        return
    finally:
        root.destroy()
    edit(job)


def review(parent, tiles, text):
    top = tk.Toplevel(parent)
    top.title("逐字核对")
    ttk.Label(top, text="点击排除切错的格子。红色表示跳过。", padding=10).pack()
    bar = ttk.Frame(top, padding=8)
    bar.pack()
    skipped = {k + 1 for k in range(len(text)) if k not in tiles}
    results = []
    buttons = {}
    imgs = []

    def toggle(n):
        if n in skipped:
            skipped.remove(n)
        else:
            skipped.add(n)
        buttons[n].configure(bg="#ffc7b8" if n in skipped else "white")

    for k, c in enumerate(text):
        tile = tiles.get(k)
        img = Image.new("L", (56, 48), 255)
        if tile is not None:
            t = Image.fromarray(255 - tile)
            t.thumbnail((52, 44))
            img.paste(t, ((56 - t.width) // 2, (48 - t.height) // 2))
        imgs.append(ImageTk.PhotoImage(img))
        n = k + 1
        buttons[n] = tk.Button(
            bar,
            text=c,
            image=imgs[-1],
            compound="top",
            command=lambda j=n: toggle(j),
            bg="#ffc7b8" if n in skipped else "white",
            state="disabled" if tile is None else "normal",
        )
        buttons[n].grid(column=k % 8, row=k // 8, padx=2, pady=2)

    def accept():
        if len(skipped) < len(text):
            results.append(sorted(skipped))
        top.destroy()

    ttk.Button(top, text="保存选中的字形", command=accept).pack(pady=8)
    top.transient(parent)
    top.grab_set()
    top.wait_window()
    return results[0] if results else None


def edit(job, test=False):
    job = Path(job)
    cfg = read_json(job)
    root = tk.Tk()
    if test:
        root.withdraw()
    root.title("个人笔迹 · 单行标注")
    nav = ttk.Frame(root, padding=8)
    nav.pack(fill="x")
    info = tk.StringVar()
    ttk.Label(
        root,
        text="紧贴一行框选 1 到 16 个连续汉字，避开标点和涂改。核对后可继续框选。",
        padding=5,
    ).pack()
    ttk.Label(root, textvariable=info, padding=5).pack()
    canvas = tk.Canvas(root, background="#ecf1f4", highlightthickness=0)
    canvas.pack()
    page = 0

    def show(i):
        nonlocal page
        page = i % len(cfg["photos"])
        item = cfg["photos"][page]
        im = picture(job.parent / item["file"])
        shown = im.copy()
        shown.thumbnail(
            (
                max(450, root.winfo_screenwidth() - 100),
                max(240, root.winfo_screenheight() - 255),
            ),
            Image.Resampling.LANCZOS,
        )
        canvas.img = ImageTk.PhotoImage(shown)
        canvas.im = im
        canvas.factor = (shown.width / im.width, shown.height / im.height)
        canvas.configure(width=shown.width, height=shown.height)
        canvas.delete("all")
        canvas.create_image(0, 0, image=canvas.img, anchor="nw")
        for line in item["lines"]:
            canvas.create_rectangle(
                *[a * canvas.factor[j % 2] for j, a in enumerate(line["box"])],
                outline="#098d5b",
                width=2,
            )
        info.set(
            f"照片 {page + 1} / {len(cfg['photos'])}     本图 {len(item['lines'])} 段     标注已自动保存"
        )

    def undo():
        lines = cfg["photos"][page]["lines"]
        if lines:
            lines.pop()
            save_json(job, cfg)
            show(page)

    def begin(e):
        canvas.delete("box")
        canvas.start = e.x, e.y

    def move(e):
        if getattr(canvas, "start", None):
            canvas.delete("box")
            canvas.create_rectangle(
                *canvas.start, e.x, e.y, outline="#d63d22", width=2, tags="box"
            )

    def end(e):
        if not getattr(canvas, "start", None):
            return
        x, y = canvas.start
        canvas.start = None
        sx, sy = canvas.factor
        w, h = canvas.im.size
        a, u = sorted((round(x / sx), max(0, min(w, round(e.x / sx)))))
        b, v = sorted((round(y / sy), max(0, min(h, round(e.y / sy)))))
        if min(u - a, v - b) < 6:
            return
        label = simpledialog.askstring(
            "对应原文", "从左到右输入框里的汉字", parent=root
        )
        if not label:
            return
        text = "".join(label.split())
        if not text or len(text) > 16:
            return messagebox.showwarning("框选范围", "请选择 1 到 16 个字。")
        try:
            arr = cv.cvtColor(
                np.asarray(canvas.im.crop((a, b, u, v))), cv.COLOR_RGB2BGR
            )
            skip = review(root, split_row(arr, text), text)
            if skip is not None:
                cfg["photos"][page]["lines"].append(
                    {"box": [a, b, u, v], "text": text, "skip": skip}
                )
                save_json(job, cfg)
                show(page)
        except (
            OSError,
            ValueError,
            RuntimeError,
            cv.error,
            KeyError,
            AssertionError,
        ) as err:
            messagebox.showerror("请重新框选", str(err))

    def output():
        info.set("正在生成 PDF，请稍候…")
        root.update_idletasks()
        try:
            r = convert(job)
            messagebox.showinfo(
                "生成完成",
                f"个人样本覆盖 {r['coverage_percent']}% 的汉字。\n{job.parent / 'handwritten.pdf'}",
            )
        except (
            OSError,
            ValueError,
            RuntimeError,
            cv.error,
            KeyError,
            AssertionError,
        ) as exc:
            messagebox.showerror("未能生成 PDF", str(exc))
        finally:
            show(page)

    canvas.bind("<ButtonPress-1>", begin)
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<ButtonRelease-1>", end)
    for txt, fn in [
        ("上一张", lambda: show(page - 1)),
        ("下一张", lambda: show(page + 1)),
        ("撤销本图最后一行", undo),
        ("生成 PDF", output),
    ]:
        ttk.Button(nav, text=txt, command=fn).pack(side="left", padx=4)
    show(0)
    if test:
        root.update_idletasks()
        root.destroy()
    else:
        root.mainloop()


if __name__ == "__main__":
    choose()
