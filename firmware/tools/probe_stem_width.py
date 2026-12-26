"""Measure thin-stroke risk in a generated note4_font_*.h header.

Counts isolated 1px horizontal ink runs (the strokes an e-paper panel fades,
which read as broken) as a fraction of all ink, for the strings actually shown
on the desktop. Run it after regenerating a font; lower is safer.

Usage: python probe_stem_width.py <font.h> [more.h ...]
"""
import re
import sys
from pathlib import Path

ENTRY_RE = re.compile(r"\{0x([0-9A-Fa-f]+), (\d+)U, (\d+), (\d+), (-?\d+), (-?\d+), (\d+)\}")
BYTES_RE = re.compile(r"0x([0-9A-Fa-f]{2})")
TEXT = "执行中全部运行正常继续思考已完成上下翻页未连接离线待命待审批异常中断自动监控中"


def load(path):
    text = Path(path).read_text(encoding="utf-8")
    blob = bytes(int(b, 16) for b in BYTES_RE.findall(text.split("kEntries[", 1)[0]))
    glyphs = {}
    for cp, off, w, h, xo, yo, adv in ENTRY_RE.findall(text.split("kEntries[", 1)[1]):
        w, h = int(w), int(h)
        glyphs[int(cp, 16)] = (blob[int(off):int(off) + ((w + 7) // 8) * h], w, h)
    return glyphs


def measure(path):
    glyphs = load(path)
    ink = thin = 0
    per = {}
    for ch in TEXT:
        g = glyphs.get(ord(ch))
        if not g:
            continue
        data, w, h = g
        rb = (w + 7) // 8
        gi = gt = 0
        for ry in range(h):
            row = data[ry * rb: ry * rb + rb]
            x = 0
            while x < w:
                if row[x >> 3] & (0x80 >> (x & 7)):
                    s = x
                    while x < w and row[x >> 3] & (0x80 >> (x & 7)):
                        x += 1
                    gi += x - s
                    if x - s == 1:
                        gt += 1
                else:
                    x += 1
        ink += gi
        thin += gt
        if gi:
            per[ch] = gt / gi
    worst = sorted(per.items(), key=lambda kv: -kv[1])[:6]
    print(f"{Path(path).name}: ink={ink} isolated-1px-runs={thin} ratio={thin / max(ink, 1):.3f}")
    print("  worst glyphs: " + " ".join(f"{c}:{r:.2f}" for c, r in worst))


for p in sys.argv[1:]:
    measure(p)
