"""Print glyph metrics of the generated bitmap fonts, read straight from the C headers.

Used to align baselines and centre text in boxes when retuning layout coordinates.
"""
import re
import sys
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent.parent / "components" / "note4_ui" / "font"
ENTRY_RE = re.compile(r"\{0x([0-9A-Fa-f]+), (\d+)U, (\d+), (\d+), (-?\d+), (-?\d+), (\d+)\}")
LINE_H_RE = re.compile(r"kFont = \{\s*(\d+),")
SAMPLE = {
    "zh": "设置声音提醒系统监控未连接中优小雨量",
    "latin": "AQI0123456789%HUB",
}


def load(name):
    text = (FONT_DIR / f"note4_font_{name}.h").read_text(encoding="utf-8")
    line_h = int(LINE_H_RE.search(text).group(1))
    ents = {}
    for cp, _off, w, h, xo, yo, adv in ENTRY_RE.findall(text.split("kEntries[", 1)[1]):
        ents[int(cp, 16)] = (int(w), int(h), int(xo), int(yo), int(adv))
    return line_h, ents


def main():
    for name in sys.argv[1:]:
        line_h, ents = load(name)
        kind = "zh" if name.startswith("zh") else "latin"
        rows = []
        for ch in SAMPLE[kind]:
            g = ents.get(ord(ch))
            if g is None:
                continue
            w, h, xo, yo, adv = g
            rows.append((ch, w, h, xo, yo, adv, yo, yo + h - 1))
        if not rows:
            continue
        advs = {r[5] for r in rows}
        yos = {r[6] for r in rows}
        bottoms = {r[7] for r in rows}
        print(f"{name}: line_h={line_h} count={len(ents)}")
        print(f"  advance={sorted(advs)} ink_top(y+yo)={sorted(yos)} ink_bottom(y+yo+h-1)={sorted(bottoms)}")
        for r in rows[:6]:
            print(f"    '{r[0]}' w={r[1]} h={r[2]} xo={r[3]} yo={r[4]} adv={r[5]}")


if __name__ == "__main__":
    main()
