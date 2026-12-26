#!/usr/bin/env python3
"""Generate crisp 1bpp fonts and monochrome weather icons for Zectrix NOTE4 firmware.

Chinese UI fonts (zh16/zh18) are rasterized with FreeType's "light" auto-hinting
and a low coverage threshold, which keeps stems continuous and counters open on
the 1bpp grid instead of thresholding Pillow's unhinted rendering at 50%.
Latin/display fonts keep the Pillow path.

Font locations are overridable via environment variables so the script runs on
Linux/macOS/Windows; the CJK face must be a SIL OFL 1.1 licensed one
(Noto Sans SC / 思源黑体) so the derived bitmaps can be redistributed.
"""

import math
import os
from pathlib import Path

import freetype
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
UI_DIR = ROOT / "components" / "note4_ui"
FONT_DIR = UI_DIR / "font"
FONT_DIR.mkdir(parents=True, exist_ok=True)

# macOS-only; only needed to regenerate the DIN numeric fonts.
DIN_BOLD = os.environ.get("NOTE4_DIN_BOLD", "/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf")
HEITI_SC = "/System/Library/Fonts/STHeiti Medium.ttc"
HIRAGINO = "/System/Library/Fonts/Hiragino Sans GB.ttc"

# Open-licensed CJK face for the UI fonts: Noto Sans SC (SIL OFL 1.1).
# Override with NOTE4_CJK_FONT if it lives elsewhere.
_CJK_CANDIDATES = [
    os.environ.get("NOTE4_CJK_FONT"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf",
    "C:/Windows/Fonts/NotoSansSC-VF.ttf",
]
CJK_FONT = next((p for p in _CJK_CANDIDATES if p and Path(p).exists()), None)

# Coverage (0-255) above which a pixel is ink. Deliberately low: see rasterize_glyph_cjk.
CJK_THRESHOLD = int(os.environ.get("NOTE4_CJK_THRESHOLD", "80"))

# Design weight applied to the font's wght axis (ignored by static faces). At the
# regular weight LIGHT hinting snaps horizontal stems to exactly 1px, which an
# e-paper panel renders visibly faded between two white rows (broken-looking
# strokes): at 16px, 13% of all ink pixels are such isolated 1px runs. Bolder
# weights snap the stems to 2px. The weight is per size because a stem grows by
# the same number of pixels while the glyph box does not: at 16px wght 500 is
# the heaviest that keeps 量/器/警/赢 legible (550 fills the counters of 量),
# while 18px still has open counters at 550.
CJK_WEIGHTS = {16: int(os.environ.get("NOTE4_CJK_WEIGHT_16", "500")),
               18: int(os.environ.get("NOTE4_CJK_WEIGHT_18", "550"))}


def collect_zh_codepoints():
    """Collect ASCII + CJK punctuation + all GB2312 Level-1 + common Level-2 chars."""
    cps = set(range(0x20, 0x7F))
    extra = (
        "°·—~「」『』，。、！？：；（）《》“”‘’…℃›✓×"
        "廿闰腊霾晴穹鹭驿麓莞圳湛韶肇揭汕泸滁亳濮漯鹤衢丽台嘉绍舟温宁苏锡常镇扬泰盐淮宿连徐芜蚌马铜安黄阜六池宣榕莆泉漳龙南柳桂梧防钦贵玉百贺河来崇"
        "越秀天河海珠荔湾白云黄埔番禺花都南沙从化增城福田罗湖宝安龙岗龙华坪山光明盐田"
        "朝阳海淀东城西城丰台石景山通州昌平顺义大兴房山静安徐汇浦东黄浦长宁普陀虹口杨浦闵行武侯锦江青羊金牛成华雁塔碑林莲湖西湖拱墅滨江余杭鼓楼玄武秦淮"
        "渝中江北南岸武昌汉口汉阳洪山岳麓芙蓉天心开福雨花思明湖里翔安集美"
        "行到水穷处坐看云起时王维知行合一致良知王阳明流水不争先争的是滔滔不绝"
        "不以物喜不以己悲范仲淹功不唐捐玉汝于成陆游山重水复疑无路柳暗花明又一村"
        "长风破浪会有时直挂云帆济沧海李白海内存知己天涯若比邻王勃"
        "博观而约取厚积而薄发苏轼宁静致远淡泊明志诸葛亮"
        "路漫漫其修远兮吾将上下而求索屈原千磨万击还坚劲任尔东西南北风郑燮"
        "苔花如米小也学牡丹开袁枚莫愁前路无知己天下谁人不识君高适"
        "春风得意马蹄疾一日看尽长安花孟郊欲穷千里目更上一层楼王之涣"
        "采菊东篱下悠然见南山陶渊明落霞与孤鹜齐飞秋水共长天一色王勃"
        "大鹏一日同风起扶摇直上九万里沉舟侧畔千帆过病树前头万木春刘禹锡"
        "静以修身俭以养德非淡泊无以明志非宁静无以致远"
        "胜人者有力自胜者强老子君子和而不同孔子敏而好学不耻下问"
        "岁寒然后知松柏之后凋也温故而知新可以为师矣"
        "凡事预则立不预则废礼记纸上得来终觉浅绝知此事要躬行"
        "少年易老学难成一寸光阴不可轻朱熹盛年不重来一日难再晨"
        "千里之行始于足下九层之台起于累土合抱之木生于毫末"
        "心有猛虎细嗅蔷薇慢品人间烟火色闲观万事岁月长"
        "但行好事莫问前程保持热爱奔赴山海日拱一卒功不唐捐"
        "星光不问赶路人时光不负有心人追风赶月莫停留平芜尽处是春山"
        "万物皆有裂痕那是光照进来的地方顺境不骄逆境不馁"
        "以欢喜心过生活以平常心生情味静水流深沧笙踏歌"
    )
    for ch in extra:
        cps.add(ord(ch))

    # All GB2312 Level-1 (areas 16..55, 3755 most common simplified Chinese chars)
    for area in range(16, 56):
        for pos in range(1, 95):
            if area == 55 and pos > 89:
                break
            b = bytes([area + 0xA0, pos + 0xA0])
            try:
                ch = b.decode("gb2312")
                if len(ch) == 1:
                    cps.add(ord(ch))
            except UnicodeDecodeError:
                pass

    return sorted(cps)


def rasterize_glyph(font, ch, canvas_w, canvas_h, baseline_y, threshold):
    img = Image.new("L", (canvas_w, canvas_h), 0)
    draw = ImageDraw.Draw(img)
    draw.text((2, baseline_y), ch, fill=255, font=font, anchor="ls")
    adv = int(round(font.getlength(ch)))
    px = img.load()

    min_x, min_y = canvas_w, canvas_h
    max_x, max_y = -1, -1
    for y in range(canvas_h):
        for x in range(canvas_w):
            if px[x, y] >= threshold:
                if x < min_x: min_x = x
                if x > max_x: max_x = x
                if y < min_y: min_y = y
                if y > max_y: max_y = y

    if max_x < min_x:
        return (0, 0, 0, 0, max(adv, 3), b"")

    w = max_x - min_x + 1
    h = max_y - min_y + 1
    x_off = min_x - 2
    y_off = min_y  # relative to top of line box
    row_bytes = (w + 7) // 8
    data = bytearray(row_bytes * h)
    for ry in range(h):
        for rx in range(w):
            if px[min_x + rx, min_y + ry] >= threshold:
                data[ry * row_bytes + (rx // 8)] |= (0x80 >> (rx & 7))
    return (w, h, x_off, y_off, max(adv, w + max(0, x_off)), bytes(data))


def rasterize_glyph_cjk(face, ch, baseline_y, threshold):
    """Rasterize one CJK glyph for the 1bpp panel: FreeType "light" hinting + low threshold.

    FT_LOAD_TARGET_LIGHT snaps horizontal stems/edges to the pixel grid and
    leaves vertical stems at their outlines' width, then the anti-aliased
    coverage is thresholded. That combination is what keeps 16-18 px CJK
    readable on a 1bpp grid: stems stay continuous, and the vertical strokes
    are not inflated, so counters (the insides of 月, 雨, 里, 车...) stay open.
    Both alternatives were tried on the densest UI glyphs and rejected:
      - FT_LOAD_TARGET_NORMAL (the default auto-hinter) fills the counters of
        dense glyphs at low thresholds and shatters strokes at high ones.
      - FT_LOAD_TARGET_MONO leaves 1px holes inside stems.
    A *low* threshold (well under 128) is required with LIGHT so partial
    coverage on a stem still registers as ink; see CJK_THRESHOLD.

    `baseline_y` is the baseline position inside the line box; every glyph in a
    font shares it so mixed CJK/Latin text sits on one baseline.
    """
    face.load_char(ch, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_TARGET_LIGHT)
    slot = face.glyph
    adv = int(round(slot.advance.x / 64.0))
    bmp = slot.bitmap
    w, h, pitch = bmp.width, bmp.rows, abs(bmp.pitch)
    if w == 0 or h == 0:
        return (0, 0, 0, 0, max(adv, 3), b"")

    buf = bytes(bmp.buffer)
    row_bytes = (w + 7) // 8
    data = bytearray(row_bytes * h)
    for ry in range(h):
        src = buf[ry * pitch: ry * pitch + pitch]
        for rx in range(w):
            if src[rx] >= threshold:
                data[ry * row_bytes + (rx // 8)] |= (0x80 >> (rx & 7))

    x_off = slot.bitmap_left
    y_off = baseline_y - slot.bitmap_top
    return (w, h, x_off, y_off, max(adv, x_off + w), bytes(data))


def write_bitmap_font_header(path, guard, ns_name, line_height, glyphs_meta, bitmap_blob):
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"// Auto-generated by firmware/tools/generate_ui_assets.py\n")
        f.write(f"#ifndef {guard}\n#define {guard}\n\n")
        f.write("#include <cstdint>\n#include \"note4_font.h\"\n\n")
        f.write(f"namespace {ns_name} {{\n\n")

        f.write(f"inline constexpr uint8_t kBitmaps[{len(bitmap_blob)}] = {{\n")
        for i in range(0, len(bitmap_blob), 16):
            chunk = bitmap_blob[i:i+16]
            f.write("    " + ", ".join(f"0x{b:02X}" for b in chunk) + ",\n")
        f.write("};\n\n")

        f.write(f"inline constexpr Note4GlyphEntry kEntries[{len(glyphs_meta)}] = {{\n")
        for cp, off, w, h, xo, yo, adv in glyphs_meta:
            f.write(f"    {{0x{cp:04X}, {off}U, {w}, {h}, {xo}, {yo}, {adv}}},\n")
        f.write("};\n\n")

        f.write(f"inline constexpr Note4BitmapFont kFont = {{\n")
        f.write(f"    {line_height}, {len(glyphs_meta)}U, kEntries, kBitmaps\n")
        f.write("};\n\n")
        f.write(f"}}  // namespace {ns_name}\n\n#endif  // {guard}\n")


def generate_font(font_path, font_index, size, line_h, baseline_y, threshold, cps, out_path, guard, ns_name):
    font = ImageFont.truetype(font_path, size, index=font_index)
    blob = bytearray()
    entries = []
    cw, ch = size * 2 + 8, line_h + 10
    for cp in cps:
        w, h, xo, yo, adv, data = rasterize_glyph(font, chr(cp), cw, ch, baseline_y, threshold)
        off = len(blob)
        blob.extend(data)
        entries.append((cp, off, w, h, xo, yo, adv))
    write_bitmap_font_header(out_path, guard, ns_name, line_h, entries, blob)
    print(f"Generated {out_path.name}: {len(entries)} glyphs, {len(blob)} bitmap bytes ({(len(blob)+len(entries)*12)/1024:.1f} KB total)")
    return entries, blob


def generate_cjk_font(font_path, px, line_h, baseline_y, threshold, weight, cps, out_path, guard, ns_name):
    """Generate a CJK font with FreeType. See rasterize_glyph_cjk."""
    face = freetype.Face(font_path)
    face.set_char_size(px * 64, 0, 72, 72)
    if face.has_multiple_masters and weight is not None:
        # Takes design coordinates (the library scales to 16.16 itself).
        face.set_var_design_coords([weight])
    blob = bytearray()
    entries = []
    for cp in cps:
        w, h, xo, yo, adv, data = rasterize_glyph_cjk(face, chr(cp), baseline_y, threshold)
        # Note4Canvas::Pixel only clamps to the canvas, not to the line box, so a
        # glyph that pokes out of the line box would bleed into the next row.
        if w and (yo < 0 or yo + h > line_h):
            raise SystemExit(f"{out_path.name}: glyph U+{cp:04X} '{chr(cp)}' ({w}x{h} at x{xo:+d} y{yo:+d}) escapes the {line_h}px line box")
        off = len(blob)
        blob.extend(data)
        entries.append((cp, off, w, h, xo, yo, adv))
    write_bitmap_font_header(out_path, guard, ns_name, line_h, entries, blob)
    print(f"Generated {out_path.name}: {len(entries)} glyphs, {len(blob)} bitmap bytes ({(len(blob)+len(entries)*12)/1024:.1f} KB total)")
    return entries, blob


# -----------------------------------------------------------------------------
# Crisp Monochrome Weather Icons (48x48 and 24x24) + Micro Icons (12x12)
# Supersampled 4x then hard-thresholded to 1bpp for razor-sharp e-paper strokes
# -----------------------------------------------------------------------------
def draw_cloud(d, ox, oy, sc, filled=False, fill_paper=False, sw=2.3):
    # Clean balanced cloud silhouette using circles + flat bottom rect
    # Coordinates in 48x48 logical space
    w = max(1, int(round(sw * sc)))
    # Circles: left bump, main top bump, right bump
    circles = [
        (16.0, 29.0, 6.2),
        (24.0, 22.0, 8.8),
        (33.5, 29.0, 6.0),
    ]
    base_y = 35.2
    if filled:
        for cx, cy, r in circles:
            d.ellipse([(ox+cx-r)*sc, (oy+cy-r)*sc, (ox+cx+r)*sc, (oy+cy+r)*sc], fill=255)
        d.rectangle([(ox+15.5)*sc, (oy+24.0)*sc, (ox+33.8)*sc, (oy+base_y)*sc], fill=255)
        return

    # Draw outer silhouette at +w/2 then carve interior to 0 for super clean uniform stroke!
    for cx, cy, r in circles:
        rr = r + sw / 2.0
        d.ellipse([(ox+cx-rr)*sc, (oy+cy-rr)*sc, (ox+cx+rr)*sc, (oy+cy+rr)*sc], fill=255)
    d.rectangle([(ox+15.5)*sc, (oy+23.0)*sc, (ox+33.8)*sc, (oy+base_y + sw/2.0)*sc], fill=255)

    inner_val = 0  # carve white interior (also masks sun behind cloud in partly-cloudy!)
    for cx, cy, r in circles:
        rr = max(0.5, r - sw / 2.0)
        d.ellipse([(ox+cx-rr)*sc, (oy+cy-rr)*sc, (ox+cx+rr)*sc, (oy+cy+rr)*sc], fill=inner_val)
    d.rectangle([(ox+15.5)*sc, (oy+23.5)*sc, (ox+33.8)*sc, (oy+base_y - sw/2.0)*sc], fill=inner_val)


def draw_sun(d, cx, cy, r, ray_in, ray_out, sc, sw=2.3, skip_angles=()):
    w = max(1, int(round(sw * sc)))
    rr_out = r + sw / 2.0
    rr_in = max(0.5, r - sw / 2.0)
    d.ellipse([(cx-rr_out)*sc, (cy-rr_out)*sc, (cx+rr_out)*sc, (cy+rr_out)*sc], fill=255)
    d.ellipse([(cx-rr_in)*sc, (cy-rr_in)*sc, (cx+rr_in)*sc, (cy+rr_in)*sc], fill=0)
    for deg in range(0, 360, 45):
        if deg in skip_angles:
            continue
        rad = math.radians(deg)
        x0 = cx + math.cos(rad) * ray_in
        y0 = cy + math.sin(rad) * ray_in
        x1 = cx + math.cos(rad) * ray_out
        y1 = cy + math.sin(rad) * ray_out
        d.line([(x0*sc, y0*sc), (x1*sc, y1*sc)], fill=255, width=w)


def render_weather_icon(kind, size):
    ss = 4
    sc = (size * ss) / 48.0
    img = Image.new("L", (size * ss, size * ss), 0)
    d = ImageDraw.Draw(img)
    sw = 2.6 if size >= 40 else 3.6
    w_px = max(1, int(round(sw * sc)))

    if kind == "sunny":
        draw_sun(d, 24, 24, 8.8, 13.0, 18.2, sc, sw=sw)
    elif kind == "partly_cloudy":
        draw_sun(d, 16.5, 16.5, 5.8, 9.2, 12.6, sc, sw=sw, skip_angles=(45, 90))
        draw_cloud(d, 2.5, 2.0, sc, filled=False, sw=sw)
    elif kind == "cloudy":
        draw_cloud(d, 0.0, -1.0, sc, filled=False, sw=sw)
    elif kind == "light_rain":
        draw_cloud(d, 0.0, -6.0, sc, filled=False, sw=sw)
        for rx in (16.5, 24.5, 32.5):
            d.line([(rx*sc, 33.5*sc), ((rx-2.5)*sc, 40.5*sc)], fill=255, width=w_px)
    elif kind == "heavy_rain":
        draw_cloud(d, 0.0, -7.0, sc, filled=True, sw=sw)
        for rx in (14.5, 21.5, 28.5, 35.5):
            d.line([(rx*sc, 32.5*sc), ((rx-3.0)*sc, 41.5*sc)], fill=255, width=w_px)
    elif kind == "thunderstorm":
        draw_cloud(d, 0.0, -6.5, sc, filled=False, sw=sw)
        # Bold lightning bolt
        poly = [(25*sc, 27*sc), (18*sc, 36*sc), (23.5*sc, 36*sc),
                (20.5*sc, 44.5*sc), (31*sc, 33.5*sc), (25.5*sc, 33.5*sc)]
        d.polygon(poly, fill=255)
    elif kind == "fog":
        draw_cloud(d, 0.0, -9.5, sc, filled=False, sw=sw)
        for y, x0, x1 in [(30.5, 9.5, 38.5), (35.5, 13.5, 34.5), (40.5, 10.5, 30.5)]:
            d.line([(x0*sc, y*sc), (x1*sc, y*sc)], fill=255, width=w_px)
    elif kind == "snow":
        draw_cloud(d, 0.0, -6.5, sc, filled=False, sw=sw)
        r = 2.3 if size >= 40 else 2.8
        for sx, sy in [(15.5, 35.0), (24.0, 38.5), (32.5, 35.0), (19.5, 42.5), (28.5, 42.5)]:
            d.ellipse([(sx-r)*sc, (sy-r)*sc, (sx+r)*sc, (sy+r)*sc], fill=255)

    down = img.resize((size, size), Image.Resampling.BILINEAR)
    px = down.load()
    row_bytes = (size + 7) // 8
    out = bytearray(row_bytes * size)
    for y in range(size):
        for x in range(size):
            if px[x, y] >= 120:
                out[y * row_bytes + (x // 8)] |= (0x80 >> (x & 7))
    return bytes(out)


def render_micro_icons():
    # Crisp hand-crafted 12x12 location pin & water droplet
    pin = [
        "...######...",
        "..##....##..",
        ".##..##..##.",
        ".#..####..#.",
        ".#..####..#.",
        ".##..##..##.",
        "..##....##..",
        "...##..##...",
        "....####....",
        ".....##.....",
        ".....##.....",
        "............",
    ]
    drop = [
        ".....##.....",
        ".....##.....",
        "....####....",
        "...##..##...",
        "..##....##..",
        ".##......##.",
        ".#........#.",
        ".#...##...#.",
        ".##......##.",
        "..##....##..",
        "...######...",
        "............",
    ]
    def pack(rows):
        out = bytearray(2 * 12)
        for y, r in enumerate(rows):
            for x, ch in enumerate(r):
                if ch == "#":
                    out[y * 2 + (x // 8)] |= (0x80 >> (x & 7))
        return bytes(out)
    return pack(pin), pack(drop)


def write_weather_icons_header(path):
    kinds = ["sunny", "partly_cloudy", "cloudy", "light_rain",
             "heavy_rain", "thunderstorm", "fog", "snow"]
    pin_bytes, drop_bytes = render_micro_icons()
    with open(path, "w", encoding="utf-8") as f:
        f.write("// Auto-generated by firmware/tools/generate_ui_assets.py\n")
        f.write("#ifndef NOTE4_WEATHER_ICONS_H_\n#define NOTE4_WEATHER_ICONS_H_\n\n")
        f.write("#include <cstddef>\n#include <cstdint>\n\n")
        f.write("enum class WeatherIconId : uint8_t {\n")
        f.write("    kSunny = 0,\n    kPartlyCloudy = 1,\n    kCloudy = 2,\n")
        f.write("    kLightRain = 3,\n    kHeavyRain = 4,\n    kThunderstorm = 5,\n")
        f.write("    kFog = 6,\n    kSnow = 7,\n};\n\n")
        f.write("namespace note4_weather_icons {\n\n")

        for sz, label in [(48, "48"), (24, "24")]:
            stride = (sz + 7) // 8
            f.write(f"inline constexpr int kSize{label} = {sz};\n")
            f.write(f"inline constexpr uint8_t kIcons{label}[8][{stride * sz}] = {{\n")
            for k in kinds:
                data = render_weather_icon(k, sz)
                f.write(f"    {{  // {k}\n")
                for i in range(0, len(data), 16):
                    chunk = data[i:i+16]
                    f.write("        " + ", ".join(f"0x{b:02X}" for b in chunk) + ",\n")
                f.write("    },\n")
            f.write("};\n\n")

        f.write("inline constexpr int kMicroSize = 12;\n")
        f.write("inline constexpr uint8_t kLocationPin12[24] = {\n    " +
                ", ".join(f"0x{b:02X}" for b in pin_bytes) + "\n};\n")
        f.write("inline constexpr uint8_t kHumidityDrop12[24] = {\n    " +
                ", ".join(f"0x{b:02X}" for b in drop_bytes) + "\n};\n\n")
        f.write("}  // namespace note4_weather_icons\n\n#endif  // NOTE4_WEATHER_ICONS_H_\n")
    print(f"Generated {path.name}")


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", choices=["cjk", "legacy", "icons"], action="append",
                    help="generate only these groups (default: all that this host can build)")
    args = ap.parse_args()
    only = set(args.only or [])

    zh_cps = collect_zh_codepoints()

    if "cjk" in only or not only:
        if CJK_FONT is None:
            raise SystemExit("No CJK font found. Install Noto Sans SC (OFL 1.1) or set NOTE4_CJK_FONT=/path/to/font.ttc")
        # UI Chinese + ASCII: "light"-hinted Noto Sans SC (OFL 1.1), wght 500/550, low threshold.
        # Body 16px / heading 18px. 12-14px CJK cannot hold dense strokes on a
        # 1bpp grid. Line box = ascender + 5px descender room, the measured
        # extent of '|', 'g', 'j' and friends, so nothing bleeds into the next row.
        generate_cjk_font(CJK_FONT, 16, 21, 16, CJK_THRESHOLD, CJK_WEIGHTS[16], zh_cps,
                          FONT_DIR / "note4_font_zh16.h",
                          "NOTE4_FONT_ZH16_H_", "note4_font_zh16")
        generate_cjk_font(CJK_FONT, 18, 23, 18, CJK_THRESHOLD, CJK_WEIGHTS[18], zh_cps,
                          FONT_DIR / "note4_font_zh18.h",
                          "NOTE4_FONT_ZH18_H_", "note4_font_zh18")

    if "legacy" in only or not only:
        # macOS-only faces. Skip gracefully elsewhere.
        if Path(DIN_BOLD).exists() and Path(HEITI_SC).exists():
            _generate_legacy_fonts(zh_cps)
        else:
            print("Skipping DIN/STHeiti fonts (not found on this host)")

    if "icons" in only or not only:
        # Monochrome weather icons (48x48, 24x24, 12x12)
        write_weather_icons_header(UI_DIR / "include" / "weather_icons.h")


def _generate_legacy_fonts(zh_cps):
    """macOS-only faces kept for upstream parity: DIN numerics + 12/14px STHeiti."""
    # 1. Hero Clock font (DIN Alternate Bold 62px): digits + colon + dash + space
    clock_cps = sorted(ord(c) for c in " 0123456789:-")
    generate_font(DIN_BOLD, 0, 62, 56, 51, 130, clock_cps,
                  FONT_DIR / "note4_font_clock62.h",
                  "NOTE4_FONT_CLOCK62_H_", "note4_font_clock62")

    # 2. Hero Temp font (DIN Alternate Bold 42px): digits + minus + degree + C
    temp_cps = sorted(ord(c) for c in " 0123456789-°C")
    generate_font(DIN_BOLD, 0, 42, 40, 35, 130, temp_cps,
                  FONT_DIR / "note4_font_temp42.h",
                  "NOTE4_FONT_TEMP42_H_", "note4_font_temp42")

    # 3. Bold small digits/ASCII (DIN Alternate Bold 15px) for forecast range & percentages
    num15_cps = sorted(ord(c) for c in " 0123456789-%~°/C:AQI.")
    generate_font(DIN_BOLD, 0, 15, 15, 13, 102, num15_cps,
                  FONT_DIR / "note4_font_num15.h",
                  "NOTE4_FONT_NUM15_H_", "note4_font_num15")

    # 4. Crisp 12px Chinese + ASCII (Heiti SC Medium, compact for date/metrics/status)
    generate_font(HEITI_SC, 1, 12, 14, 12, 102, zh_cps,
                  FONT_DIR / "note4_font_zh12.h",
                  "NOTE4_FONT_ZH12_H_", "note4_font_zh12")

    # 5. Crisp 14px Chinese + ASCII (Heiti SC Medium, clear for location/weather/quote)
    generate_font(HEITI_SC, 1, 14, 16, 14, 104, zh_cps,
                  FONT_DIR / "note4_font_zh14.h",
                  "NOTE4_FONT_ZH14_H_", "note4_font_zh14")

    # 6. Monochrome weather icons (48x48, 24x24, 12x12)
    write_weather_icons_header(UI_DIR / "include" / "weather_icons.h")


if __name__ == "__main__":
    main()
