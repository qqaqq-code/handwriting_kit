# Handwriting Kit · 中文 PDF 手写排版

用几张自己的笔记照片，为中文 PDF 建立个人字库。程序在原文位置绘制手写字形，保留可搜索、可复制的文字层和原页书签。处理过程可以在本机 CPU 上完成。

[下载源码 ZIP](https://github.com/qqaqq-code/handwriting_kit/archive/refs/heads/main.zip) · [实现原理与 AI 标注指令](WORKFLOW.md)

| 切字核对 | PDF 首页 |
| --- | --- |
| ![用合成笔记切出的 24 个字](docs/proof.png) | ![排版后可搜索的 PDF 示意](docs/demo.png) |

上图由自带字体合成，展示的是程序的处理流程。仓库不包含真实用户照片或个人字库。

## 先试一次

建议使用 Python 3.12 和独立虚拟环境。下载并解压源码，或克隆仓库，在项目目录中运行以下命令。

```sh
python -m pip install -r requirements.txt
python handwriting.py demo example
```

程序会在空目录 `example` 中创建测试材料，生成三页 PDF，检查文字、书签和可见墨迹。打开 `example/run/handwritten.pdf` 即可查看。重复运行时请换一个新的空目录。

## 换成自己的照片和 PDF

### 桌面窗口

```sh
python label.py
```

1. 选择一份横排、可以选中文字的中文 PDF，再选择同一个人的几张 JPG 或 PNG 照片，指定一个空目录。
2. 在照片中框选连续的 3 到 12 个汉字，键入相应原文。优先标注目标 PDF 里常出现的字，避开标点、涂改和相邻行。
3. 逐字检查，点掉切错的格子，保存。可跨照片继续添加样本。
4. 选择「生成 PDF」。在任务目录中查看 `handwritten.pdf`、`preview.png` 和覆盖率报告 `report.json`。

窗口需要 Tkinter。可运行 `python -m tkinter` 检查安装。没有桌面环境时，可直接编辑下方的行标注。

### 命令行或读图助手

```sh
python handwriting.py init job input.pdf note1.jpg note2.jpg
```

读图助手可按 [WORKFLOW.md 中的任务指令](WORKFLOW.md) 填写 `job/job.json`。也可以手工编辑其中每张照片的 `lines`。坐标取自新生成的 `job/photo-*.png`，以下仅示意字段格式。

```json
{"box": [120, 260, 465, 316], "text": "今天阳光很好", "skip": [3]}
```

`box` 对应左、上、右、下边界。`skip` 从 1 开始计数，此例跳过第三个字。程序本身没有内置整页手写 OCR。

```sh
python handwriting.py proof job/job.json
python handwriting.py render job/job.json
```

查看 `proof-*.png` 核对切片，修改标注后可再次生成。使用 `python handwriting.py label job/job.json` 可以回到窗口继续标注。

## 怎样读结果

- **真实字形**来自照片。一个字有多个样本时，程序会轮换使用。
- **缺字**由龙藏体补齐，并根据样本拟合字形宽高。英文字母和数字主要使用 Kalam。两套字体都没有的字符尽量保留原貌。
- **覆盖率**按原文中汉字出现次数统计。例如 100 个位置中有 70 个用了照片切片，覆盖率就是 70%。这个数字不衡量笔迹相似度。`report.json` 中的 `missing` 列出了值得优先补写的字。

适合白底、横排、有真实文字层的 PDF。纯扫描件、旋转页面和复杂文字图层需先处理。生成后请放大核对图表、公式、易混字和连笔字。再次渲染会更新任务目录中的同名输出文件。

## 数据与字体

桌面标注和渲染无需调用外部 API。若使用云端读图助手，照片会进入所选服务的处理范围。任务目录含个人笔迹和原文信息，建议保存在仓库外。

随附字体为 [Long Cang](assets/longcang-OFL.txt) 和 [Kalam](assets/kalam-OFL.txt)，各自的 SIL Open Font License 文件位于 `assets/`。个人字库的设计参考了 [handwriting-engine](https://github.com/8-321/handwriting-engine)。
