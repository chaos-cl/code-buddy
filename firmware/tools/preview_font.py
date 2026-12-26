"""Render a text sample with a generated note4_font_*.h by replaying
Note4Canvas::TextUtf8 semantics, so the header can be eyeballed before flashing.

Usage: python preview_font.py <font.h> <out.png> [--scale N] [--sample TEXT]
"""
import argparse
import re
from pathlib import Path

import numpy as np
from PIL import Image

SAMPLES = [
    "未连接 HUB",
    "需运行 CLI 启动聚合服务",
    "本地 Agent 聚合服务未开启",
    "在电脑终端运行以下指令即可实时同步状态",
    "code-buddy agent serve",
    "支持: Codex/AGY/ZCode/Claude/DSH/OBF",
    "警赢器量智醒置读输需晶",
    "gjpqy()[]|/ 0123456789 %",
]


def load(path: Path):
    src = path.read_text(encoding="utf-8")
    bmp = bytes(int(b, 16) for b in re.findall(r"0x([0-9A-Fa-f]{2})", src.split("kBitmaps[")[1].split("};")[0]))
    ents_blk = src.split("kEntries[")[1].split("};")[0]
    pat = r"\{0x([0-9A-F]+),\s*(\d+)U,\s*(\d+),\s*(\d+),\s*(-?\d+),\s*(-?\d+),\s*(\d+)\}"
    ents = {}
    for m in re.finditer(pat, ents_blk):
        cp, off, w, h, xo, yo, adv = m.groups()
        ents[int(cp, 16)] = (int(off), int(w), int(h), int(xo), int(yo), int(adv))
    line_h = int(re.search(r"kFont = \{\s*(\d+),", src).group(1))
    return bmp, ents, line_h


def glyph(bmp, ents, cp):
    e = ents.get(cp) or ents.get(ord("?"))
    if e is None:
        return None
    off, w, h, xo, yo, adv = e
    if w == 0 or h == 0:
        return np.zeros((1, 1), np.uint8), xo, yo, adv
    stride = (w + 7) // 8
    rows = [np.unpackbits(np.frombuffer(bmp[off + y * stride: off + y * stride + stride], np.uint8), bitorder="big")[:w] for y in range(h)]
    return np.array(rows, np.uint8), xo, yo, adv


def render(bmp, ents, line_h, text, scale):
    W = sum((ents.get(ord(c)) or (0, 0, 0, 0, 0, 4))[5] for c in text) + 4
    H = line_h + 2
    canvas = np.ones((H, W), np.uint8)
    x = 2
    for c in text:
        g = glyph(bmp, ents, ord(c))
        if g is None:
            x += 4
            continue
        ink, xo, yo, adv = g
        h, w = ink.shape
        y0, x0 = yo, x + xo
        ya, xa, yb, xb = max(0, y0), max(0, x0), min(H, y0 + h), min(W, x0 + w)
        if xb > xa and yb > ya:
            canvas[ya:yb, xa:xb][ink[ya - y0: yb - y0, xa - x0: xb - x0] > 0] = 0
        x += adv
    return Image.fromarray(canvas * 255).resize((W * scale, H * scale), Image.NEAREST)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("header")
    ap.add_argument("out")
    ap.add_argument("--scale", type=int, default=4)
    a = ap.parse_args()
    bmp, ents, line_h = load(Path(a.header))
    imgs = [render(bmp, ents, line_h, s, a.scale) for s in SAMPLES]
    W = max(i.width for i in imgs) + 8
    H = sum(i.height + 6 for i in imgs) + 4
    sheet = Image.new("L", (W, H), 255)
    y = 2
    for im in imgs:
        sheet.paste(im, (4, y))
        y += im.height + 6
    sheet.save(a.out)
    print(f"{Path(a.header).name}: {len(ents)} glyphs, line_h {line_h} -> {a.out} {sheet.size}")


if __name__ == "__main__":
    main()
